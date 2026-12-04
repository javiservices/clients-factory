<?php

namespace App\Repository;

use App\Entity\BillingRecord;
use App\Entity\Client;
use Doctrine\Bundle\DoctrineBundle\Repository\ServiceEntityRepository;
use Doctrine\Persistence\ManagerRegistry;

/**
 * @extends ServiceEntityRepository<BillingRecord>
 */
class BillingRecordRepository extends ServiceEntityRepository
{
    public function __construct(ManagerRegistry $registry)
    {
        parent::__construct($registry, BillingRecord::class);
    }

    //    /**
    //     * @return BillingRecord[] Returns an array of BillingRecord objects
    //     */
    //    public function findByExampleField($value): array
    //    {
    //        return $this->createQueryBuilder('b')
    //            ->andWhere('b.exampleField = :val')
    //            ->setParameter('val', $value)
    //            ->orderBy('b.id', 'ASC')
    //            ->setMaxResults(10)
    //            ->getQuery()
    //            ->getResult()
    //        ;
    //    }

    //    public function findOneBySomeField($value): ?BillingRecord
    //    {
    //        return $this->createQueryBuilder('b')
    //            ->andWhere('b.exampleField = :val')
    //            ->setParameter('val', $value)
    //            ->getQuery()
    //            ->getOneOrNullResult()
    //        ;
    //    }

    /**
     * @return BillingRecord[] Returns an array of BillingRecord objects
     */
    public function findByClientAndPeriod($client, \DateTimeInterface $startDate, \DateTimeInterface $endDate): array
    {
        return $this->createQueryBuilder('b')
            ->andWhere('b.client = :client')
            ->andWhere('b.billingDate >= :startDate')
            ->andWhere('b.billingDate <= :endDate')
            ->andWhere('b.invoice IS NULL')
            ->andWhere('b.isBilled = false')
            ->setParameter('client', $client)
            ->setParameter('startDate', $startDate)
            ->setParameter('endDate', $endDate)
            ->orderBy('b.billingDate', 'ASC')
            ->getQuery()
            ->getResult()
        ;
    }

    /**
     * @return BillingRecord[] Returns an array of BillingRecord objects
     */
    public function findByInvoice($invoice): array
    {
        return $this->createQueryBuilder('b')
            ->andWhere('b.invoice = :invoice')
            ->setParameter('invoice', $invoice)
            ->orderBy('b.billingDate', 'ASC')
            ->getQuery()
            ->getResult()
        ;
    }

    /**
     * Comprueba si el socio ya tiene algún registro de facturación en el mes natural dado.
     */
    public function findOneByClientAndMonth(Client $client, \DateTimeInterface $date): ?BillingRecord
    {
        $monthStart = \DateTimeImmutable::createFromInterface($date)->modify('first day of this month 00:00:00');
        $monthEnd   = \DateTimeImmutable::createFromInterface($date)->modify('last day of this month 23:59:59');

        return $this->createQueryBuilder('b')
            ->andWhere('b.client = :client')
            ->andWhere('b.billingDate >= :start')
            ->andWhere('b.billingDate <= :end')
            ->setParameter('client', $client)
            ->setParameter('start', $monthStart)
            ->setParameter('end', $monthEnd)
            ->orderBy('b.billingDate', 'ASC')
            ->setMaxResults(1)
            ->getQuery()
            ->getOneOrNullResult();
    }

    /**
     * Devuelve un mapa [clientId => BillingRecord] de clientes ya facturados en el mes dado.
     *
     * @return array<int, BillingRecord>
     */
    public function findBilledMapForMonth(\DateTimeInterface $date): array
    {
        $monthStart = \DateTimeImmutable::createFromInterface($date)->modify('first day of this month 00:00:00');
        $monthEnd   = \DateTimeImmutable::createFromInterface($date)->modify('last day of this month 23:59:59');

        /** @var BillingRecord[] $rows */
        $rows = $this->createQueryBuilder('b')
            ->andWhere('b.billingDate >= :start')
            ->andWhere('b.billingDate <= :end')
            ->setParameter('start', $monthStart)
            ->setParameter('end', $monthEnd)
            ->orderBy('b.billingDate', 'ASC')
            ->getQuery()
            ->getResult();

        $map = [];
        foreach ($rows as $row) {
            $cid = $row->getClient()?->getId();
            if ($cid !== null && !isset($map[$cid])) {
                $map[$cid] = $row;
            }
        }

        return $map;
    }
}
