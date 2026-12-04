<?php

namespace App\Service;

/**
 * Servicio para la generación de Remesas Bancarias SEPA en formato XML ISO 20022
 * pain.008.001.02 (Adeudo Directo SEPA - Esquema Básico CORE / Cuaderno 19.14).
 */
class SepaXmlService
{
    /**
     * Genera el contenido XML de la remesa SEPA pain.008.001.02.
     *
     * @param array $creditor Datos del acreedor (name, cif, iban, bic?, creditor_id?, creditor_suffix?)
     * @param array $transactions Lista de recibos [
     *   'id' => int|string,
     *   'amount' => float,
     *   'client_id' => int,
     *   'client_name' => string,
     *   'client_iban' => string,
     *   'mandate_id' => ?string,
     *   'mandate_date' => \DateTimeInterface|null,
     *   'concept' => string
     * ]
     * @param \DateTimeInterface|null $collectionDate Fecha de cobro deseada (por defecto +2 días hábiles)
     *
     * @throws \InvalidArgumentException Si faltan datos obligatorios del acreedor, IBAN inválido o no hay recibos válidos.
     */
    public function generateDirectDebitXml(
        array $creditor,
        array $transactions,
        ?\DateTimeInterface $collectionDate = null
    ): string {
        $creditorNameRaw = trim((string) ($creditor['name'] ?? ''));
        $creditorCif     = strtoupper((string) preg_replace('/[^A-Za-z0-9]/', '', (string) ($creditor['cif'] ?? '')));
        $creditorIban    = $this->normalizeIban((string) ($creditor['iban'] ?? ''));
        $creditorBic     = strtoupper((string) preg_replace('/[^A-Za-z0-9]/', '', (string) ($creditor['bic'] ?? '')));

        if ($creditorNameRaw === '' || $creditorCif === '' || !$this->isValidIban($creditorIban)) {
            throw new \InvalidArgumentException(
                'Faltan datos fiscales válidos del acreedor (Razón social, NIF/CIF o IBAN de empresa).'
            );
        }

        $creditorName = $this->sanitizeText($creditorNameRaw, 70);
        if ($creditorName === '') {
            throw new \InvalidArgumentException('El nombre/razón social de la empresa no es válido para SEPA.');
        }

        // Identificador del Acreedor SEPA (AT-02): usar el facilitado o calcularlo según ISO 7064 MOD 97-10
        $creditorId = preg_replace('/[^A-Za-z0-9]/', '', (string) ($creditor['creditor_id'] ?? ''));
        if ($creditorId === '') {
            $suffix = (string) ($creditor['creditor_suffix'] ?? '000');
            $country = substr($creditorIban, 0, 2) ?: 'ES';
            $creditorId = $this->buildCreditorIdentifier($creditorCif, $suffix, $country);
        }

        // Filtrar y validar recibos ANTES de calcular NbOfTxs y CtrlSum para garantizar cuadre exacto
        $validTransactions = [];
        $ctrlSumCents = 0;

        foreach ($transactions as $index => $tx) {
            $amountCents = (int) round(((float) ($tx['amount'] ?? 0)) * 100);
            if ($amountCents <= 0) {
                continue;
            }

            $txIban = $this->normalizeIban((string) ($tx['client_iban'] ?? ''));
            if (!$this->isValidIban($txIban)) {
                continue;
            }

            $validTransactions[] = [
                'index'        => $index,
                'id'           => $tx['id'] ?? ($index + 1),
                'amount_cents' => $amountCents,
                'client_id'    => $tx['client_id'] ?? ($index + 1),
                'client_name'  => $this->sanitizeText((string) ($tx['client_name'] ?? ('Cliente ' . ($tx['client_id'] ?? ($index + 1)))), 70) ?: ('Cliente ' . ($index + 1)),
                'client_iban'  => $txIban,
                'mandate_id'   => $tx['mandate_id'] ?? ('MANDATO-' . ($tx['client_id'] ?? ($index + 1))),
                'mandate_date' => $tx['mandate_date'] ?? null,
                'concept'      => $this->sanitizeText((string) ($tx['concept'] ?? 'Cuota gimnasio'), 140) ?: 'Cuota gimnasio',
            ];
            $ctrlSumCents += $amountCents;
        }

        $nbOfTxs = count($validTransactions);
        if ($nbOfTxs === 0) {
            throw new \InvalidArgumentException(
                'No hay cobros con IBAN válido para generar la remesa SEPA en este periodo.'
            );
        }

        $ctrlSumFormatted = number_format($ctrlSumCents / 100, 2, '.', '');
        $now = new \DateTime();
        $minCollectionDate = (new \DateTime('today'))->modify('+2 weekdays');
        $colDate = ($collectionDate && $collectionDate >= $minCollectionDate)
            ? $collectionDate
            : $minCollectionDate;

        $msgId = substr('CF' . $now->format('YmdHis') . bin2hex(random_bytes(3)), 0, 35);
        $pmtInfId = substr('PMT' . $now->format('YmdHis') . bin2hex(random_bytes(2)), 0, 35);

        $doc = new \DOMDocument('1.0', 'UTF-8');
        $doc->formatOutput = true;

        $root = $doc->createElementNS('urn:iso:std:iso:20022:tech:xsd:pain.008.001.02', 'Document');
        $root->setAttributeNS(
            'http://www.w3.org/2001/XMLSchema-instance',
            'xsi:schemaLocation',
            'urn:iso:std:iso:20022:tech:xsd:pain.008.001.02 pain.008.001.02.xsd'
        );
        $doc->appendChild($root);

        $cstmrDrctDbtInitn = $doc->createElement('CstmrDrctDbtInitn');
        $root->appendChild($cstmrDrctDbtInitn);

        // ─── Group Header ───
        $grpHdr = $doc->createElement('GrpHdr');
        $cstmrDrctDbtInitn->appendChild($grpHdr);

        $this->addTextElement($doc, $grpHdr, 'MsgId', $msgId);
        $this->addTextElement($doc, $grpHdr, 'CreDtTm', $now->format('Y-m-d\TH:i:s'));
        $this->addTextElement($doc, $grpHdr, 'NbOfTxs', (string) $nbOfTxs);
        $this->addTextElement($doc, $grpHdr, 'CtrlSum', $ctrlSumFormatted);

        $initgPty = $doc->createElement('InitgPty');
        $grpHdr->appendChild($initgPty);
        $this->addTextElement($doc, $initgPty, 'Nm', $creditorName);
        $initgPtyId = $doc->createElement('Id');
        $orgId = $doc->createElement('OrgId');
        $othr = $doc->createElement('Othr');
        $this->addTextElement($doc, $othr, 'Id', $creditorId);
        $orgId->appendChild($othr);
        $initgPtyId->appendChild($orgId);
        $initgPty->appendChild($initgPtyId);

        // ─── Payment Information ───
        $pmtInf = $doc->createElement('PmtInf');
        $cstmrDrctDbtInitn->appendChild($pmtInf);

        $this->addTextElement($doc, $pmtInf, 'PmtInfId', $pmtInfId);
        $this->addTextElement($doc, $pmtInf, 'PmtMtd', 'DD');
        $this->addTextElement($doc, $pmtInf, 'BtchBookg', 'true');
        $this->addTextElement($doc, $pmtInf, 'NbOfTxs', (string) $nbOfTxs);
        $this->addTextElement($doc, $pmtInf, 'CtrlSum', $ctrlSumFormatted);

        $pmtTpInf = $doc->createElement('PmtTpInf');
        $pmtInf->appendChild($pmtTpInf);
        $svcLvl = $doc->createElement('SvcLvl');
        $this->addTextElement($doc, $svcLvl, 'Cd', 'SEPA');
        $pmtTpInf->appendChild($svcLvl);
        $lclInstrm = $doc->createElement('LclInstrm');
        $this->addTextElement($doc, $lclInstrm, 'Cd', 'CORE');
        $pmtTpInf->appendChild($lclInstrm);
        $this->addTextElement($doc, $pmtTpInf, 'SeqTp', 'RCUR');

        $this->addTextElement($doc, $pmtInf, 'ReqdColltnDt', $colDate->format('Y-m-d'));

        // Creditor (Acreedor)
        $cdtr = $doc->createElement('Cdtr');
        $this->addTextElement($doc, $cdtr, 'Nm', $creditorName);
        $pmtInf->appendChild($cdtr);

        // Creditor Account (Cuenta del acreedor)
        $cdtrAcct = $doc->createElement('CdtrAcct');
        $cdtrAcctId = $doc->createElement('Id');
        $this->addTextElement($doc, $cdtrAcctId, 'IBAN', $creditorIban);
        $cdtrAcct->appendChild($cdtrAcctId);
        $pmtInf->appendChild($cdtrAcct);

        // Creditor Agent (Banco del acreedor)
        $cdtrAgt = $doc->createElement('CdtrAgt');
        $finInstnId = $doc->createElement('FinInstnId');
        if ($this->isValidBic($creditorBic)) {
            $this->addTextElement($doc, $finInstnId, 'BIC', $creditorBic);
        } else {
            $otherBic = $doc->createElement('Othr');
            $this->addTextElement($doc, $otherBic, 'Id', 'NOTPROVIDED');
            $finInstnId->appendChild($otherBic);
        }
        $cdtrAgt->appendChild($finInstnId);
        $pmtInf->appendChild($cdtrAgt);

        $this->addTextElement($doc, $pmtInf, 'ChrgBr', 'SLEV');

        // Creditor Scheme Identification (Identificador de Acreedor SEPA AT-02)
        $cdtrSchmeId = $doc->createElement('CdtrSchmeId');
        $schmeId = $doc->createElement('Id');
        $prvtId = $doc->createElement('PrvtId');
        $schmeOthr = $doc->createElement('Othr');
        $this->addTextElement($doc, $schmeOthr, 'Id', $creditorId);
        $schmeNm = $doc->createElement('SchmeNm');
        $this->addTextElement($doc, $schmeNm, 'Prtry', 'SEPA');
        $schmeOthr->appendChild($schmeNm);
        $prvtId->appendChild($schmeOthr);
        $schmeId->appendChild($prvtId);
        $cdtrSchmeId->appendChild($schmeId);
        $pmtInf->appendChild($cdtrSchmeId);

        // ─── Direct Debit Transactions ───
        $today = new \DateTime('today');
        foreach ($validTransactions as $tx) {
            $endToEnd = substr((string) preg_replace('/[^A-Za-z0-9\/\-]/', '', 'E2E-' . $tx['id'] . '-' . $tx['client_id']), 0, 35);
            $mandateId = substr((string) preg_replace('/[^A-Za-z0-9\/\-]/', '', (string) $tx['mandate_id']), 0, 35);

            $mDate = $tx['mandate_date'];
            if ($mDate instanceof \DateTimeInterface) {
                $mandateDate = ($mDate > $today ? $today : $mDate)->format('Y-m-d');
            } else {
                $mandateDate = '2024-01-01';
            }

            $drctDbtTxInf = $doc->createElement('DrctDbtTxInf');
            $pmtInf->appendChild($drctDbtTxInf);

            $pmtId = $doc->createElement('PmtId');
            $this->addTextElement($doc, $pmtId, 'EndToEndId', $endToEnd);
            $drctDbtTxInf->appendChild($pmtId);

            $instdAmt = $doc->createElement('InstdAmt');
            $instdAmt->appendChild($doc->createTextNode(number_format($tx['amount_cents'] / 100, 2, '.', '')));
            $instdAmt->setAttribute('Ccy', 'EUR');
            $drctDbtTxInf->appendChild($instdAmt);

            $drctDbtTx = $doc->createElement('DrctDbtTx');
            $mndtRltdInf = $doc->createElement('MndtRltdInf');
            $this->addTextElement($doc, $mndtRltdInf, 'MndtId', $mandateId);
            $this->addTextElement($doc, $mndtRltdInf, 'DtOfSgntr', $mandateDate);
            $drctDbtTx->appendChild($mndtRltdInf);
            $drctDbtTxInf->appendChild($drctDbtTx);

            $dbtrAgt = $doc->createElement('DbtrAgt');
            $dbtrFinInstnId = $doc->createElement('FinInstnId');
            $dbtrOthr = $doc->createElement('Othr');
            $this->addTextElement($doc, $dbtrOthr, 'Id', 'NOTPROVIDED');
            $dbtrFinInstnId->appendChild($dbtrOthr);
            $dbtrAgt->appendChild($dbtrFinInstnId);
            $drctDbtTxInf->appendChild($dbtrAgt);

            $dbtr = $doc->createElement('Dbtr');
            $this->addTextElement($doc, $dbtr, 'Nm', $tx['client_name']);
            $drctDbtTxInf->appendChild($dbtr);

            $dbtrAcct = $doc->createElement('DbtrAcct');
            $dbtrAcctId = $doc->createElement('Id');
            $this->addTextElement($doc, $dbtrAcctId, 'IBAN', $tx['client_iban']);
            $dbtrAcct->appendChild($dbtrAcctId);
            $drctDbtTxInf->appendChild($dbtrAcct);

            $rmtInf = $doc->createElement('RmtInf');
            $this->addTextElement($doc, $rmtInf, 'Ustrd', $tx['concept']);
            $drctDbtTxInf->appendChild($rmtInf);
        }

        return $doc->saveXML();
    }

    /**
     * Calcula el Identificador del Acreedor SEPA (AT-02) según ISO 7064 (Módulo 97-10).
     * Ejemplo para España: ES + 2 dígitos de control + sufijo (3 dígitos, por defecto 000) + NIF/CIF.
     */
    public function buildCreditorIdentifier(string $nifCif, string $suffix = '000', string $country = 'ES'): string
    {
        $cleanNif = strtoupper((string) preg_replace('/[^A-Za-z0-9]/', '', $nifCif));
        $cleanCountry = strtoupper(substr((string) preg_replace('/[^A-Za-z]/', '', $country), 0, 2)) ?: 'ES';
        $cleanSuffix = str_pad(substr((string) preg_replace('/[^0-9]/', '', $suffix), 0, 3), 3, '0', STR_PAD_LEFT);

        $checkDigits = str_pad((string) (98 - $this->mod97($cleanNif . $cleanCountry . '00')), 2, '0', STR_PAD_LEFT);

        return $cleanCountry . $checkDigits . $cleanSuffix . $cleanNif;
    }

    public function normalizeIban(?string $iban): string
    {
        return strtoupper((string) preg_replace('/[^A-Za-z0-9]/', '', (string) $iban));
    }

    /**
     * Valida formato y dígito de control IBAN (ISO 13616 / ISO 7064 MOD 97-10).
     */
    public function isValidIban(?string $iban): bool
    {
        $clean = $this->normalizeIban($iban);
        if (!preg_match('/^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$/', $clean)) {
            return false;
        }
        if (str_starts_with($clean, 'ES') && strlen($clean) !== 24) {
            return false;
        }

        $rearranged = substr($clean, 4) . substr($clean, 0, 4);
        return $this->mod97($rearranged) === 1;
    }

    public function isValidBic(?string $bic): bool
    {
        $clean = strtoupper((string) preg_replace('/[^A-Za-z0-9]/', '', (string) $bic));
        return (bool) preg_match('/^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$/', $clean);
    }

    /**
     * Calcula módulo 97 sin depender de la extensión bcmath.
     */
    private function mod97(string $alnum): int
    {
        $numeric = '';
        $len = strlen($alnum);
        for ($i = 0; $i < $len; $i++) {
            $ch = $alnum[$i];
            if (ctype_alpha($ch)) {
                $numeric .= (string) (ord(strtoupper($ch)) - 55);
            } else {
                $numeric .= $ch;
            }
        }

        $rem = 0;
        $numLen = strlen($numeric);
        for ($i = 0; $i < $numLen; $i++) {
            $rem = ($rem * 10 + (int) $numeric[$i]) % 97;
        }

        return $rem;
    }

    private function addTextElement(\DOMDocument $doc, \DOMElement $parent, string $tagName, string $value): \DOMElement
    {
        $el = $doc->createElement($tagName);
        $el->appendChild($doc->createTextNode($value));
        $parent->appendChild($el);

        return $el;
    }

    /**
     * Sanitiza y translitera texto para cumplir con el estándar bancario SEPA (ASCII / EPC).
     */
    public function sanitizeText(string $text, int $maxLength = 70): string
    {
        $text = trim($text);

        $replacements = [
            'Á' => 'A', 'É' => 'E', 'Í' => 'I', 'Ó' => 'O', 'Ú' => 'U', 'Ü' => 'U', 'Ñ' => 'N',
            'á' => 'a', 'é' => 'e', 'í' => 'i', 'ó' => 'o', 'ú' => 'u', 'ü' => 'u', 'ñ' => 'n',
            'ç' => 'c', 'Ç' => 'C', '&' => 'y',
        ];
        $text = strtr($text, $replacements);

        $ascii = @iconv('UTF-8', 'ASCII//TRANSLIT//IGNORE', $text);
        if ($ascii !== false) {
            $text = $ascii;
        }

        // Caracteres autorizados en EPC SEPA: A-Z a-z 0-9 / - ? : ( ) . , ' + y espacio
        $text = (string) preg_replace('/[^A-Za-z0-9\/\-\?\:\(\)\.\,\'\+\s]/', ' ', $text);
        $text = (string) preg_replace('/\s+/', ' ', $text);

        return substr(trim($text), 0, $maxLength);
    }
}
