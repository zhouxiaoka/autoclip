-- 认证推荐配置（Certified Setup）分层成功率看板（独立并行观测，不修改官方 v4 success_rate.sql）。
-- 目标口径：大盘产品成功率 >= 85–90%，认证推荐配置（certified）95–99%。
-- 分层定义（与官方 v4 保持完全一致的 user_hard / user_x / flow 末次 attempt 口径）：
--   certified              : provider IN ('deepseek', 'dashscope', 'seed', 'apimart')（含赞助商 apimart 全口径）
--   certified_excl_apimart : provider IN ('deepseek', 'dashscope', 'seed')（不含 apimart 纯官商对照口径，独立附加行）
--   experimental_local     : provider IN ('ollama', 'lmstudio')
--   other_cloud            : 其他已记录的云端/兼容服务商（openai / gemini / api88 / cometapi / infistar / poyo / compatible 等）
--   unattributed           : 未带 provider 属性的早期失败

-- 查询 1：按配置分层（setup_tier）的按次 / 按流程 / 按设备成功率
WITH version_releases AS (
  SELECT '1.5.7' AS app_version, {release_1_5_7} AS released_at_text
  UNION ALL
  SELECT '1.5.8' AS app_version, {release_1_5_8} AS released_at_text
  UNION ALL
  SELECT '1.5.9' AS app_version, {release_1_5_9} AS released_at_text
), base AS (
  SELECT
    toString(coalesce(properties.attempt_id, toString(uuid))) AS aid,
    argMax(toString(coalesce(properties.flow_id, properties.attempt_id, toString(uuid))), timestamp) AS fid,
    argMax(person_id, timestamp) AS pid,
    max(timestamp) AS ts,
    max(toInt(properties.attempt_sequence)) AS seq,
    argMax(toString(properties.outcome), timestamp) AS o_raw,
    argMax(coalesce(toString(properties.error_code), ''), timestamp) AS ec,
    argMax(coalesce(toString(properties.upstream_error_type), ''), timestamp) AS ue,
    argMax(coalesce(toString(properties.retry_of), ''), timestamp) AS rof,
    argMax(lower(coalesce(toString(properties.provider), '')), timestamp) AS provider
  FROM events
  LEFT JOIN version_releases vr ON vr.app_version = toString(properties.app_version)
  WHERE event IN ('studio_generation_finished', 'studio_production_finished')
    AND toString(properties.analytics_environment) = 'production'
    AND toString(properties.runtime) = 'desktop'
    AND timestamp >= toDateTime({date_from}, 'UTC')
    AND timestamp < toDateTime({date_to}, 'UTC')
    AND person_id NOT IN COHORT {internal_cohort_id}
    AND (vr.app_version IS NULL OR vr.app_version = '' OR (vr.released_at_text != '' AND timestamp >= toDateTime(nullIf(vr.released_at_text, ''), 'UTC')))
  GROUP BY aid
), chained AS (
  SELECT b.*,
    multiIf(p4.aid != '', p4.fid, p3.aid != '', p3.fid, p2.aid != '', p2.fid, p1.aid != '', p1.fid, b.fid) AS chain_fid,
    multiIf(r.retried != '', 0, 1) AS leaf
  FROM base b
  LEFT JOIN base p1 ON b.rof = p1.aid
  LEFT JOIN base p2 ON p1.rof = p2.aid
  LEFT JOIN base p3 ON p2.rof = p3.aid
  LEFT JOIN base p4 ON p3.rof = p4.aid
  LEFT JOIN (SELECT DISTINCT rof AS retried FROM base WHERE rof != '') r ON r.retried = b.aid
), c AS (
  SELECT *,
    multiIf(
      provider IN ('deepseek', 'dashscope', 'seed', 'apimart'), 'certified',
      provider IN ('ollama', 'lmstudio'), 'experimental_local',
      provider != '', 'other_cloud',
      'unattributed'
    ) AS setup_tier,
    multiIf(o_raw IN ('completed', 'success'), 'success', o_raw = 'partial', 'partial', o_raw IN ('cancelled', 'canceled'), 'cancelled', 'error') AS o,
    (o = 'cancelled'
      OR ec IN ('authentication', 'llm_auth_invalid', 'invalid_key', 'insufficient_quota', 'llm_not_configured', 'cancelled', 'user_cancelled')
      OR ue IN ('invalid_key', 'insufficient_quota', 'permission_denied')) AS user_hard,
    (user_hard OR ec IN ('connection', 'source_too_short', 'source_no_audio', 'source_unreadable', 'source_blocked', 'source_not_found', 'source_unsupported')) AS user_x,
    (o = 'success' OR NOT user_hard) AS qual_all,
    (o = 'success' OR NOT user_x) AS qual_prod,
    (ifNull(seq, 0), leaf, ts) AS ord
  FROM chained
), flows AS (
  SELECT chain_fid AS fid,
    argMax(setup_tier, ord) AS setup_tier,
    argMax(provider, ord) AS provider,
    argMax(o, ord) AS fo,
    argMax(qual_all, ord) AS fq_all,
    argMax(qual_prod, ord) AS fq_prod,
    (countIf(seq IS NOT NULL) = 0 AND sum(leaf) > 1) AS unknown
  FROM c GROUP BY chain_fid
), per_device AS (
  SELECT pid, setup_tier, argMax(o, ts) AS latest_outcome
  FROM c
  WHERE qual_prod
  GROUP BY pid, setup_tier
), per_device_no_apimart AS (
  SELECT pid, 'certified_excl_apimart' AS setup_tier, argMax(o, ts) AS latest_outcome
  FROM c
  WHERE qual_prod AND provider IN ('deepseek', 'dashscope', 'seed')
  GROUP BY pid
), t_att AS (
  SELECT setup_tier,
    countIf(o = 'success') AS ok,
    countIf(qual_all) AS q_all,
    countIf(qual_prod) AS q_prod
  FROM c GROUP BY setup_tier
  UNION ALL
  SELECT 'certified_excl_apimart' AS setup_tier,
    countIf(o = 'success') AS ok,
    countIf(qual_all) AS q_all,
    countIf(qual_prod) AS q_prod
  FROM c
  WHERE provider IN ('deepseek', 'dashscope', 'seed')
), t_flow AS (
  SELECT setup_tier,
    countIf(fo = 'success' AND NOT unknown) AS flow_ok,
    countIf(fq_all AND NOT unknown) AS fq_all,
    countIf(fq_prod AND NOT unknown) AS fq_prod
  FROM flows GROUP BY setup_tier
  UNION ALL
  SELECT 'certified_excl_apimart' AS setup_tier,
    countIf(fo = 'success' AND NOT unknown) AS flow_ok,
    countIf(fq_all AND NOT unknown) AS fq_all,
    countIf(fq_prod AND NOT unknown) AS fq_prod
  FROM flows
  WHERE provider IN ('deepseek', 'dashscope', 'seed')
), t_dev AS (
  SELECT setup_tier,
    count() AS devices,
    countIf(latest_outcome = 'success') AS success_devices
  FROM per_device GROUP BY setup_tier
  UNION ALL
  SELECT setup_tier,
    count() AS devices,
    countIf(latest_outcome = 'success') AS success_devices
  FROM per_device_no_apimart GROUP BY setup_tier
)
SELECT
  t_att.setup_tier AS setup_tier,
  t_att.ok AS ok,
  t_att.q_all AS q_all,
  t_att.q_prod AS q_prod,
  round(t_att.ok / nullIf(t_att.q_all, 0), 3) AS overall_attempt_rate,
  round(t_att.ok / nullIf(t_att.q_prod, 0), 3) AS product_attempt_rate,
  t_flow.flow_ok AS flow_ok,
  t_flow.fq_prod AS fq_prod,
  round(t_flow.flow_ok / nullIf(t_flow.fq_prod, 0), 3) AS product_flow_rate,
  coalesce(t_dev.devices, 0) AS devices,
  coalesce(t_dev.success_devices, 0) AS success_devices,
  round(t_dev.success_devices / nullIf(t_dev.devices, 0), 3) AS device_success_rate
FROM t_att
LEFT JOIN t_flow ON t_att.setup_tier = t_flow.setup_tier
LEFT JOIN t_dev ON t_att.setup_tier = t_dev.setup_tier
ORDER BY t_att.q_prod DESC, t_att.setup_tier ASC;

-- 查询 2：按版本（app_version）× 配置分层（setup_tier）对比大盘与认证推荐配置
WITH version_releases AS (
  SELECT '1.5.7' AS app_version, {release_1_5_7} AS released_at_text
  UNION ALL
  SELECT '1.5.8' AS app_version, {release_1_5_8} AS released_at_text
  UNION ALL
  SELECT '1.5.9' AS app_version, {release_1_5_9} AS released_at_text
), base AS (
  SELECT
    toString(coalesce(properties.attempt_id, toString(uuid))) AS aid,
    argMax(toString(properties.app_version), timestamp) AS app_version,
    argMax(toString(properties.outcome), timestamp) AS o_raw,
    argMax(coalesce(toString(properties.error_code), ''), timestamp) AS ec,
    argMax(coalesce(toString(properties.upstream_error_type), ''), timestamp) AS ue,
    argMax(lower(coalesce(toString(properties.provider), '')), timestamp) AS provider
  FROM events
  LEFT JOIN version_releases vr ON vr.app_version = toString(properties.app_version)
  WHERE event IN ('studio_generation_finished', 'studio_production_finished')
    AND toString(properties.analytics_environment) = 'production'
    AND toString(properties.runtime) = 'desktop'
    AND timestamp >= toDateTime({date_from}, 'UTC')
    AND timestamp < toDateTime({date_to}, 'UTC')
    AND person_id NOT IN COHORT {internal_cohort_id}
    AND (vr.app_version IS NULL OR vr.app_version = '' OR (vr.released_at_text != '' AND timestamp >= toDateTime(nullIf(vr.released_at_text, ''), 'UTC')))
  GROUP BY aid
), c AS (
  SELECT *,
    multiIf(
      provider IN ('deepseek', 'dashscope', 'seed', 'apimart'), 'certified',
      provider IN ('ollama', 'lmstudio'), 'experimental_local',
      provider != '', 'other_cloud',
      'unattributed'
    ) AS setup_tier,
    multiIf(o_raw IN ('completed', 'success'), 'success', o_raw = 'partial', 'partial', o_raw IN ('cancelled', 'canceled'), 'cancelled', 'error') AS o,
    (o = 'cancelled'
      OR ec IN ('authentication', 'llm_auth_invalid', 'invalid_key', 'insufficient_quota', 'llm_not_configured', 'cancelled', 'user_cancelled')
      OR ue IN ('invalid_key', 'insufficient_quota', 'permission_denied')) AS user_hard,
    (user_hard OR ec IN ('connection', 'source_too_short', 'source_no_audio', 'source_unreadable', 'source_blocked', 'source_not_found', 'source_unsupported')) AS user_x,
    (o = 'success' OR NOT user_x) AS qual_prod
  FROM base
)
SELECT
  app_version,
  setup_tier,
  ok,
  q_prod,
  round(ok / nullIf(q_prod, 0), 3) AS product_attempt_rate
FROM (
  SELECT
    app_version,
    setup_tier,
    countIf(o = 'success') AS ok,
    countIf(qual_prod) AS q_prod
  FROM c
  GROUP BY app_version, setup_tier
  UNION ALL
  SELECT
    app_version,
    'certified_excl_apimart' AS setup_tier,
    countIf(o = 'success') AS ok,
    countIf(qual_prod) AS q_prod
  FROM c
  WHERE provider IN ('deepseek', 'dashscope', 'seed')
  GROUP BY app_version
)
ORDER BY app_version DESC, q_prod DESC, setup_tier ASC;
