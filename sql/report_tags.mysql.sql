CREATE TABLE IF NOT EXISTS `collectors_reporttag` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `name` VARCHAR(100) NOT NULL,
  `enabled` TINYINT(1) NOT NULL DEFAULT 1,
  `metric_cost` TINYINT(1) NOT NULL DEFAULT 1,
  `metric_orders` TINYINT(1) NOT NULL DEFAULT 1,
  `metric_gmv` TINYINT(1) NOT NULL DEFAULT 1,
  `metric_wallet_balance` TINYINT(1) NOT NULL DEFAULT 0,
  `metric_refund_gmv` TINYINT(1) NOT NULL DEFAULT 0,
  `metric_recharge` TINYINT(1) NOT NULL DEFAULT 0,
  `note` VARCHAR(255) NOT NULL DEFAULT '',
  `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`id`),
  UNIQUE KEY `collectors_reporttag_name_uniq` (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `collectors_reporttag` (
  `name`, `enabled`, `metric_cost`, `metric_orders`, `metric_gmv`,
  `metric_wallet_balance`, `metric_refund_gmv`, `metric_recharge`, `note`
)
VALUES
  ('瑞隆安', 1, 1, 1, 1, 0, 0, 0, ''),
  ('百年尚氏', 1, 1, 1, 1, 0, 0, 1, ''),
  ('曹清华', 1, 1, 1, 1, 0, 0, 0, ''),
  ('珍疏服-聚好麦2贴-', 1, 1, 1, 1, 0, 0, 0, ''),
  ('沙棘', 1, 1, 1, 1, 0, 0, 1, ''),
  ('桂圆', 1, 1, 1, 1, 1, 1, 1, ''),
  ('荣发', 1, 1, 1, 1, 0, 1, 1, '')
ON DUPLICATE KEY UPDATE
  `enabled` = VALUES(`enabled`),
  `metric_cost` = VALUES(`metric_cost`),
  `metric_orders` = VALUES(`metric_orders`),
  `metric_gmv` = VALUES(`metric_gmv`),
  `metric_wallet_balance` = VALUES(`metric_wallet_balance`),
  `metric_refund_gmv` = VALUES(`metric_refund_gmv`),
  `metric_recharge` = VALUES(`metric_recharge`),
  `note` = VALUES(`note`);
