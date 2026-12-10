# SQL 与 MySQL 表结构规范

仅在编写或审查 SQL / MySQL / PostgreSQL 建表、迁移示例及已授权随课 SQL 时读取。

## 硬性约定（表/列中文 COMMENT + MySQL `utf8mb4_unicode_ci`）

- **持久化中文 COMMENT 必写**：每张新表必须带表级 `COMMENT='中文业务说明'`，每个字段（含主键、数值、时间、生成列）必须带列级 `COMMENT '中文字段说明'`（状态列注明取值含义）。`--`/`#`/`/* */` 源码注释和索引 COMMENT 不能替代持久化 COMMENT；`ADD`/`MODIFY`/`CHANGE` 列时写全属性与中文 COMMENT。
- **MySQL 显式字符集与排序规则**：新建库和新建表均显式声明 `CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci`（表级可用 `DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci`），不依赖默认配置，不用 `utf8`/`utf8mb3`/`general_ci`/`0900_ai_ci` 或简写 `COLLATE unicode_ci`。
- **隐含字符集覆盖陷阱**：文本列默认继承表设置；若显式指定列字符集须同指 `utf8mb4_unicode_ci`；核对 `NCHAR`/`NVARCHAR`/`NATIONAL`/`ASCII`/`UNICODE` 或文本型 `BINARY` 属性避免隐含覆盖（真正的 `BINARY`/`VARBINARY`/`BLOB` 列不受此限）。
- **其他数据库**：PostgreSQL 用 `COMMENT ON TABLE/COLUMN` 写中文说明，不强套 MySQL 字符集语法；声称已执行时用 `SHOW CREATE TABLE` 或 `information_schema.columns` 实核。

```sql
CREATE DATABASE course_demo
    CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE TABLE activity (
    id BIGINT PRIMARY KEY AUTO_INCREMENT COMMENT '活动 ID',
    name VARCHAR(100) NOT NULL COMMENT '活动名称'
) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='活动信息表';
```

## 机械闸门（`sql_gates.py`）与豁免

`check_notes.py` 默认扫描 `sql`/`mysql`（按 MySQL）与 `postgresql`/`postgres`/`pgsql`（按 PostgreSQL）：
- `SQL201` (ERROR)：缺表级中文 COMMENT；
- `SQL202` (ERROR)：建表/ALTER 列缺中文 COMMENT；
- `SQL203` (ERROR，仅 MySQL)：建库/建表未显式声明 `utf8mb4` + `utf8mb4_unicode_ci`；
- `SQL204` (WARN)：`CREATE TABLE LIKE`/`AS SELECT` 等间接建表需人工核对。

方言标注与单块豁免（紧邻围栏前）：
- `<!-- formal-docs: sql-dialect="postgresql" reason="PG语法示例" -->`（或 `sqlite` 等）
- `<!-- formal-docs: sql-gate-ignore rules="SQL201,SQL202,SQL203" reason="旧建表语句对照" -->`
