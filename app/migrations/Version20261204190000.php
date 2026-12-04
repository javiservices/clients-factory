<?php

declare(strict_types=1);

namespace DoctrineMigrations;

use Doctrine\DBAL\Schema\Schema;
use Doctrine\Migrations\AbstractMigration;

/**
 * 1) Elimina registros de facturación duplicados del mismo cliente en el mismo mes natural
 *    conservando el primer cobro cronológico de cada mes.
 * 2) Añade columna generada billing_month (YYYYMM) + índice único (client_id, billing_month)
 *    para impedir a nivel de base de datos facturar más de 1 vez al mes a un mismo cliente.
 * 3) Añade include_in_export (por defecto true) para excluir cobros puntuales de la exportación.
 */
final class Version20261204190000 extends AbstractMigration
{
    public function getDescription(): string
    {
        return 'Deduplica billing_record por cliente y mes, impone límite único mensual y añade flag include_in_export';
    }

    public function up(Schema $schema): void
    {
        // Eliminar duplicados mensuales conservando el registro más antiguo (menor billing_date / menor id)
        $this->addSql('
            DELETE br
            FROM billing_record br
            INNER JOIN billing_record earlier
                ON br.client_id = earlier.client_id
               AND YEAR(br.billing_date) = YEAR(earlier.billing_date)
               AND MONTH(br.billing_date) = MONTH(earlier.billing_date)
               AND (
                   br.billing_date > earlier.billing_date
                   OR (br.billing_date = earlier.billing_date AND br.id > earlier.id)
               )
        ');

        $this->addSql('ALTER TABLE billing_record ADD include_in_export TINYINT(1) NOT NULL DEFAULT 1');
        $this->addSql('ALTER TABLE billing_record ADD billing_month INT GENERATED ALWAYS AS (YEAR(billing_date) * 100 + MONTH(billing_date)) STORED');
        $this->addSql('CREATE UNIQUE INDEX uniq_billing_client_month ON billing_record (client_id, billing_month)');
    }

    public function down(Schema $schema): void
    {
        $this->addSql('DROP INDEX uniq_billing_client_month ON billing_record');
        $this->addSql('ALTER TABLE billing_record DROP COLUMN billing_month');
        $this->addSql('ALTER TABLE billing_record DROP COLUMN include_in_export');
    }
}
