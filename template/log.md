# log.md — 操作日志

> 只追加，每条以固定前缀开头，可被 `grep "^## \["` 解析。
> 类型：`ingest` / `lint` / `fix`，外加写入占用的 `claim` / `done`（成对出现）。
> 格式：`## [YYYY-MM-DD] 类型 | 说明`

