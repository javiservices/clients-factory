<?php

namespace App\Controller;

use App\Entity\BillingRecord;
use App\Entity\User;
use App\Service\EncryptionService;
use App\Service\SepaXmlService;
use Doctrine\ORM\EntityManagerInterface;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpFoundation\StreamedResponse;
use Symfony\Component\Routing\Annotation\Route;

#[Route('/billing')]
class BillingController extends AbstractController
{
    /**
     * Listado y filtrado de registros de facturación.
     * Solo muestra clientes con el check de 'Gestión externa' (billable = true).
     */
    #[Route('/', name: 'app_billing_index', methods: ['GET'])]
    public function index(
        Request $request,
        EntityManagerInterface $em,
        EncryptionService $encryptionService,
        SepaXmlService $sepaXmlService
    ): Response {
        [$startDate, $endDate, $startDateStr, $endDateStr, $search] = $this->resolveFilters($request);

        $page = max(1, (int) $request->query->get('page', 1));
        $perPage = (int) $request->query->get('perPage', 25);
        if ($perPage < 10) {
            $perPage = 25;
        }

        $filteredItems = $this->fetchMatchingItems($em, $startDate, $endDate, $search, onlyExportable: false, ascending: false);

        $totalAmount = 0.0;
        $exportableAmount = 0.0;
        $exportableCount = 0;
        $excludedCount = 0;
        $uniqueClients = [];
        $recordsWithIban = 0;

        foreach ($filteredItems as $item) {
            /** @var BillingRecord $record */
            $record = $item['record'];
            $amount = $item['amount'];
            $totalAmount += $amount;
            $uniqueClients[$item['client']->getId()] = true;

            if ($record->isIncludeInExport()) {
                $exportableCount++;
                $exportableAmount += $amount;
                if (!empty($item['clientIban'])) {
                    $recordsWithIban++;
                }
            } else {
                $excludedCount++;
            }
        }

        $totalItems = count($filteredItems);
        $totalPages = max(1, (int) ceil($totalItems / $perPage));
        $currentPage = min($page, $totalPages);
        $offset = ($currentPage - 1) * $perPage;
        $pagedItems = array_slice($filteredItems, $offset, $perPage);

        $distinctClientsCount = count($uniqueClients);
        $averageAmount = $exportableCount > 0 ? ($exportableAmount / $exportableCount) : 0.0;

        $sepaMissing = $this->getMissingSepaCompanyFields($em, $sepaXmlService);

        return $this->render('billing/index.html.twig', [
            'items'                => $pagedItems,
            'totalItems'           => $totalItems,
            'totalAmount'          => $totalAmount,
            'exportableCount'      => $exportableCount,
            'excludedCount'        => $excludedCount,
            'exportableAmount'     => $exportableAmount,
            'distinctClientsCount' => $distinctClientsCount,
            'recordsWithIban'      => $recordsWithIban,
            'averageAmount'        => $averageAmount,
            'startDate'            => $startDateStr,
            'endDate'              => $endDateStr,
            'search'               => $search,
            'currentPage'          => $currentPage,
            'totalPages'           => $totalPages,
            'perPage'              => $perPage,
            'sepaReady'            => empty($sepaMissing),
            'sepaMissingFields'    => $sepaMissing,
        ]);
    }

    /**
     * Activa o desactiva si un cobro concreto se incluirá en la exportación (CSV / SEPA).
     */
    #[Route('/record/{id}/toggle-export', name: 'app_billing_toggle_export', methods: ['POST'], requirements: ['id' => '\d+'])]
    public function toggleExport(
        int $id,
        Request $request,
        EntityManagerInterface $em
    ): JsonResponse {
        $token = $request->headers->get('X-CSRF-Token') ?: (string) $request->request->get('_token', '');
        if (!$this->isCsrfTokenValid('billing_export_toggle', $token)) {
            return $this->json(['success' => false, 'message' => 'Token de seguridad inválido.'], 403);
        }

        $record = $em->getRepository(BillingRecord::class)->find($id);
        if (!$record) {
            return $this->json(['success' => false, 'message' => 'Registro de facturación no encontrado.'], 404);
        }

        $newState = !$record->isIncludeInExport();
        $record->setIncludeInExport($newState);
        $em->flush();

        return $this->json([
            'success'         => true,
            'id'              => $record->getId(),
            'includeInExport' => $newState,
            'amount'          => (float) $record->getAmount(),
            'hasIban'         => !empty($record->getClient()?->getIban()),
        ]);
    }

    /**
     * Exportación de la facturación a archivo CSV compatible con Excel.
     * Solo exporta registros con 'Gestión externa' activa (billable = true) e incluidos para exportar.
     * Columnas estrictas: Nombre, Apellidos, DNI, Fecha de cobro, Importe.
     */
    #[Route('/export/csv', name: 'app_billing_export_csv', methods: ['GET'])]
    public function exportCsv(
        Request $request,
        EntityManagerInterface $em
    ): StreamedResponse {
        [$startDate, $endDate, $startDateStr, $endDateStr, $search] = $this->resolveFilters($request);

        $items = $this->fetchMatchingItems($em, $startDate, $endDate, $search, onlyExportable: true, ascending: true);
        $filename = sprintf('facturacion_%s_a_%s.csv', $startDateStr, $endDateStr);

        $response = new StreamedResponse(function () use ($items) {
            $handle = fopen('php://output', 'w');

            // BOM UTF-8 para apertura directa e impecable en Microsoft Excel
            fputs($handle, "\xEF\xBB\xBF");

            // Solo las 5 columnas solicitadas, en el orden óptimo para gestoría/Excel
            fputcsv($handle, [
                'Nombre',
                'Apellidos',
                'DNI',
                'Fecha de cobro',
                'Importe',
            ], ';');

            foreach ($items as $item) {
                /** @var BillingRecord $record */
                $record = $item['record'];
                $client = $item['client'];

                if (!$client->isBillable() || !$record->isIncludeInExport()) {
                    continue;
                }

                $billingDateFormatted = $record->getBillingDate() ? $record->getBillingDate()->format('d/m/Y') : '';
                $amountFormatted = number_format($item['amount'], 2, ',', '');

                fputcsv($handle, [
                    $item['clientName'],
                    $item['clientSurname'],
                    $item['clientIdNumber'],
                    $billingDateFormatted,
                    $amountFormatted,
                ], ';');
            }

            fclose($handle);
        });

        $response->headers->set('Content-Type', 'text/csv; charset=UTF-8');
        $response->headers->set('Content-Disposition', 'attachment; filename="' . $filename . '"');
        $response->headers->set('Cache-Control', 'no-cache, no-store, must-revalidate');

        return $response;
    }

    /**
     * Exportación de remesa bancaria en formato XML SEPA ISO 20022 pain.008.001.02 (Norma 19 / Adeudo Directo CORE).
     * Solo incluye clientes con 'Gestión externa' activa (billable = true), incluidos para exportar y con IBAN válido.
     */
    #[Route('/export/sepa', name: 'app_billing_export_sepa', methods: ['GET'])]
    public function exportSepa(
        Request $request,
        EntityManagerInterface $em,
        SepaXmlService $sepaXmlService
    ): Response {
        [$startDate, $endDate, $startDateStr, $endDateStr, $search] = $this->resolveFilters($request);

        $missingFields = $this->getMissingSepaCompanyFields($em, $sepaXmlService);
        if (!empty($missingFields)) {
            $this->addFlash(
                'warning',
                'Antes de generar la remesa SEPA para el banco, configura en Mi Perfil: ' . implode(', ', $missingFields) . '.'
            );
            return $this->redirectToRoute('app_billing_index', [
                'start_date' => $startDateStr,
                'end_date'   => $endDateStr,
                'search'     => $search,
            ]);
        }

        try {
            $items = $this->fetchMatchingItems($em, $startDate, $endDate, $search, onlyExportable: true, ascending: true);

            /** @var User|null $currentUser */
            $currentUser = $this->getCompanyUser($em);

            $creditor = [
                'name' => $currentUser->getCompanyName(),
                'cif'  => $currentUser->getTaxId(),
                'iban' => $currentUser->getCompanyIban(),
                'bic'  => $currentUser->getCompanyBic() ?: '',
            ];

            $transactions = [];
            $invalidIbanClients = [];
            foreach ($items as $item) {
                /** @var BillingRecord $record */
                $record = $item['record'];
                $client = $item['client'];

                if (!$client->isBillable() || !$record->isIncludeInExport()) {
                    continue;
                }

                $iban = $item['clientIban'];
                if (empty($iban)) {
                    continue;
                }
                if (!$sepaXmlService->isValidIban($iban)) {
                    $invalidIbanClients[] = '#' . $client->getEffectiveClientNumber();
                    continue;
                }

                $amount = $item['amount'];
                if ($amount <= 0.001) {
                    continue;
                }

                $concept = $record->getDescription() ?: ($record->getSubscription()?->getSubscriptionType()?->getName() ?? 'Cuota gimnasio');

                $transactions[] = [
                    'id'           => $record->getId(),
                    'amount'       => $amount,
                    'client_id'    => $client->getId(),
                    'client_name'  => trim($item['clientName'] . ' ' . $item['clientSurname']),
                    'client_iban'  => $iban,
                    'mandate_id'   => 'MANDATO-' . $client->getEffectiveClientNumber(),
                    'mandate_date' => $client->getStartDate() ?? $record->getBillingDate(),
                    'concept'      => $concept,
                ];
            }

            if (empty($transactions)) {
                $extra = !empty($invalidIbanClients)
                    ? ' (IBAN inválido en: ' . implode(', ', array_slice($invalidIbanClients, 0, 5)) . ')'
                    : '';
                $this->addFlash('warning', 'No hay cobros activos con IBAN válido en este periodo para generar la remesa SEPA.' . $extra);
                return $this->redirectToRoute('app_billing_index', [
                    'start_date' => $startDateStr,
                    'end_date'   => $endDateStr,
                    'search'     => $search,
                ]);
            }

            $xml = $sepaXmlService->generateDirectDebitXml($creditor, $transactions);
            $filename = sprintf('remesa_sepa_pain_008_%s_a_%s.xml', $startDateStr, $endDateStr);

            $response = new Response($xml);
            $response->headers->set('Content-Type', 'application/xml; charset=UTF-8');
            $response->headers->set('Content-Disposition', 'attachment; filename="' . $filename . '"');
            $response->headers->set('Cache-Control', 'no-cache, no-store, must-revalidate');

            return $response;
        } catch (\Throwable $e) {
            $this->addFlash('error', 'No se pudo generar la remesa SEPA: ' . $e->getMessage());
            return $this->redirectToRoute('app_billing_index', [
                'start_date' => $startDateStr,
                'end_date'   => $endDateStr,
                'search'     => $search,
            ]);
        }
    }

    private function getCompanyUser(EntityManagerInterface $em): ?User
    {
        $user = $this->getUser();
        if ($user instanceof User) {
            return $user;
        }

        return $em->getRepository(User::class)->findOneBy([]);
    }

    /**
     * @return string[]
     */
    private function getMissingSepaCompanyFields(EntityManagerInterface $em, SepaXmlService $sepaXmlService): array
    {
        $user = $this->getCompanyUser($em);
        $missing = [];
        if (!$user || trim((string) $user->getCompanyName()) === '') {
            $missing[] = 'Razón Social';
        }
        if (!$user || trim((string) $user->getTaxId()) === '') {
            $missing[] = 'NIF / CIF';
        }
        if (!$user || !$sepaXmlService->isValidIban($user->getCompanyIban())) {
            $missing[] = 'IBAN válido de la empresa';
        }

        return $missing;
    }

    /**
     * @return array{0: \DateTime, 1: \DateTime, 2: string, 3: string, 4: string}
     */
    private function resolveFilters(Request $request): array
    {
        $defaultStart = (new \DateTime('first day of this month 00:00:00'))->format('Y-m-d');
        $defaultEnd   = (new \DateTime('last day of this month 23:59:59'))->format('Y-m-d');

        $startDateStr = $request->query->get('start_date', $defaultStart);
        $endDateStr   = $request->query->get('end_date', $defaultEnd);
        $search       = trim((string) $request->query->get('search', ''));

        try {
            $startDate = new \DateTime($startDateStr . ' 00:00:00');
        } catch (\Exception) {
            $startDate = new \DateTime($defaultStart . ' 00:00:00');
            $startDateStr = $defaultStart;
        }

        try {
            $endDate = new \DateTime($endDateStr . ' 23:59:59');
        } catch (\Exception) {
            $endDate = new \DateTime($defaultEnd . ' 23:59:59');
            $endDateStr = $defaultEnd;
        }

        return [$startDate, $endDate, $startDateStr, $endDateStr, $search];
    }

    /**
     * @return array<int, array<string, mixed>>
     */
    private function fetchMatchingItems(
        EntityManagerInterface $em,
        \DateTimeInterface $startDate,
        \DateTimeInterface $endDate,
        string $search,
        bool $onlyExportable,
        bool $ascending
    ): array {
        $qb = $em->createQueryBuilder();
        $qb->select('b', 'c', 's', 'st')
           ->from(BillingRecord::class, 'b')
           ->join('b.client', 'c')
           ->leftJoin('b.subscription', 's')
           ->leftJoin('s.subscriptionType', 'st')
           ->where('b.billingDate >= :start')
           ->andWhere('b.billingDate <= :end')
           ->andWhere('c.billable = :billable')
           ->setParameter('start', $startDate)
           ->setParameter('end', $endDate)
           ->setParameter('billable', true);

        if ($onlyExportable) {
            $qb->andWhere('b.includeInExport = :includeInExport')
               ->setParameter('includeInExport', true);
        }

        if ($ascending) {
            $qb->orderBy('b.billingDate', 'ASC')
               ->addOrderBy('c.id', 'ASC');
        } else {
            $qb->orderBy('b.billingDate', 'DESC')
               ->addOrderBy('b.id', 'DESC');
        }

        /** @var BillingRecord[] $records */
        $records = $qb->getQuery()->getResult();

        $searchNormalized = $this->normalizeSearchText($search);
        $searchTokens = preg_split('/[\s,]+/', $searchNormalized, -1, PREG_SPLIT_NO_EMPTY);

        $items = [];
        foreach ($records as $record) {
            $client = $record->getClient();
            $clientName = (string) $client->getName();
            $clientSurname = (string) $client->getSurname();
            $clientIdNumber = (string) $client->getIdNumber();
            $clientPhone = (string) $client->getPhone();
            $clientIban = $client->getIban();

            if (!empty($searchTokens)) {
                $cleanDni = str_replace(['.', '-', ' '], '', $clientIdNumber);
                $cleanPhone = str_replace(['.', '-', ' ', '+34'], '', $clientPhone);
                $cleanIban = str_replace(['.', '-', ' '], '', (string) $clientIban);
                $haystack = $this->normalizeSearchText(
                    $client->getId() . ' ' .
                    $client->getEffectiveClientNumber() . ' #' . $client->getEffectiveClientNumber() . ' ' .
                    $clientName . ' ' .
                    $clientSurname . ' ' .
                    $clientIdNumber . ' ' . $cleanDni . ' ' .
                    $clientPhone . ' ' . $cleanPhone . ' ' .
                    (string) $clientIban . ' ' . $cleanIban . ' ' .
                    (string) $record->getDescription()
                );

                $matched = true;
                foreach ($searchTokens as $token) {
                    $cleanToken = str_replace(['.', '-', '#'], '', $token);
                    if (!str_contains($haystack, $token) && ($cleanToken === '' || !str_contains($haystack, $cleanToken))) {
                        $matched = false;
                        break;
                    }
                }

                if (!$matched) {
                    continue;
                }
            }

            $items[] = [
                'record'         => $record,
                'client'         => $client,
                'clientName'     => $clientName,
                'clientSurname'  => $clientSurname,
                'clientIdNumber' => $clientIdNumber,
                'clientPhone'    => $clientPhone,
                'clientIban'     => $clientIban,
                'amount'         => (float) $record->getAmount(),
            ];
        }

        return $items;
    }

    /**
     * Normaliza texto para búsqueda insensible a acentos, diacríticos y mayúsculas.
     */
    private function normalizeSearchText(string $text): string
    {
        $lower = mb_strtolower($text, 'UTF-8');
        return strtr($lower, [
            'á' => 'a', 'à' => 'a', 'ä' => 'a', 'â' => 'a', 'ã' => 'a', 'å' => 'a',
            'é' => 'e', 'è' => 'e', 'ë' => 'e', 'ê' => 'e',
            'í' => 'i', 'ì' => 'i', 'ï' => 'i', 'î' => 'i',
            'ó' => 'o', 'ò' => 'o', 'ö' => 'o', 'ô' => 'o', 'õ' => 'o',
            'ú' => 'u', 'ù' => 'u', 'ü' => 'u', 'û' => 'u',
            'ñ' => 'n', 'ç' => 'c',
        ]);
    }
}
