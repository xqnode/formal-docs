# MySQL表结构规范

用于MySQL课程笔记、建表／迁移示例及已授权的随课SQL同步。用户已确定：表和字段必须有中文注释，字符集使用utf8mb4，排序规则使用utf8mb4_unicode_ci。这是项目规范，不宣称MySQL只支持这一种排序规则。

## 表、字段与字符设置

- 每张新表必须以表级 `COMMENT='中文业务说明'` 保存用途；每个字段必须以列级 `COMMENT '中文字段说明'` 保存含义，包括主键、整数、金额、日期时间与生成列。状态等编码字段在注释中解释实际取值；没有状态需求时不为示例新增状态列。
- 注释要有业务含义，不能用空串、英文名、字段名音译或泛称“字段说明”应付。`-- 中文`、`# 中文`、`/* 中文 */` 是SQL源码注释，不能替代持久化COMMENT；索引COMMENT也不能替代表级COMMENT。约束、索引不是业务字段，不要求给每个约束补列注释。
- 新建数据库和新建表都显式声明 `CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci`。表级可用等价的 `DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci`，不只依赖服务器或上层数据库默认值。
- utf8mb4是字符集，utf8mb4_unicode_ci是完整的排序规则名称；不能把unicode_ci称为编码，不能只写 `COLLATE unicode_ci`，也不擅自改为utf8、utf8mb3、general_ci、0900_ai_ci或bin等其他约定。
- 文本字段默认继承表设置，无需逐列重复字符集；若显式指定列字符集，必须同时明确utf8mb4_unicode_ci，避免取该字符集的其他默认排序规则；仅显式指定COLLATE时也须使用utf8mb4_unicode_ci。数字和时间字段无需伪造字符集选项，但仍须中文COMMENT。继承与覆盖规则见[MySQL列字符集说明](https://dev.mysql.com/doc/refman/8.4/en/charset-column.html)。
- ADD新增字段、MODIFY或CHANGE重定义字段时写全该列所需属性及中文COMMENT，核对原有默认值、空值限制等是否需要保留。修改表COMMENT时仍用中文业务说明。只改一列不要求重复声明整张表的COMMENT；索引调整、重命名、SELECT、INSERT、UPDATE、DELETE不要求附加无关表选项。
- 显式调整表／库字符设置时同时写清字符集与排序规则；普通ADD/MODIFY不为此额外重建或转换整表。对已有表核对实际注释与有效字符设置，不因skill更新自动执行ALTER；排序规则迁移可能影响比较与唯一约束，按已有迁移授权处理。
- 核对有效设置还要识别MySQL类型和属性的隐含覆盖：NCHAR/NVARCHAR/NATIONAL、ASCII、UNICODE或文本类型的BINARY属性可能改变字符集或排序规则，不能只看表尾设置。使用明确的目标字符集与排序规则；真正的BINARY、VARBINARY、BLOB数据列不因没有文本排序规则被拦截。同一ALTER的字符设置可以用逗号分隔，应整条语句合并核对，不把不同语句或列设置拼成表设置。

以下仅演示语法，名称与字段按当前实际业务选择：

```sql
CREATE DATABASE course_demo
    CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE TABLE activity (
    id BIGINT PRIMARY KEY AUTO_INCREMENT COMMENT '活动 ID',
    name VARCHAR(100) NOT NULL COMMENT '活动名称',
    start_time DATETIME NOT NULL COMMENT '活动开始时间'
) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='活动信息表';
```

数据库本身不要求添加MySQL不支持的库级COMMENT。注释解释字段，不能代替类型、约束、索引或业务校验；中文字符的存在也不能证明说明准确。

语法按目标版本核对[MySQL CREATE TABLE](https://dev.mysql.com/doc/refman/8.4/en/create-table.html)及[Unicode字符集与排序规则](https://dev.mysql.com/doc/refman/8.4/en/charset-unicode-sets.html)。其他数据库沿用其COMMENT等元数据机制说明中文含义，不强套MySQL字符集语法；已明确的其他数据库选型不因此更换。

## 交付与验证

1. 同步同一任务范围内的目录树、正文SQL、初始化／迁移脚本与字段解释；仅修改skill不自动迁移已交付课程或数据库。SQL执行例证按[命令验证](command-validation.md)核对。
2. 声称已执行时，通过SHOW CREATE TABLE或information_schema.columns核对实际表COMMENT、列COMMENT、有效字符集／排序规则，并确认原有数据与约束符合本次修改目标。仅静态检查、连接字符集设置或脚本存在，不等于数据库已应用。
3. 迁移涉及重定义字段时，检查属性保留、注释保留与受影响数据；不得为补注释删除库表或覆盖样例。不擅自连接或改动既有共享库。

## 默认机械闸门

`check_notes.py` 默认调用sql_gates.py，不需要额外启用配置。扫描Markdown的sql/mysql围栏（默认按MySQL检查）以及postgresql/postgres/pgsql围栏或标注 `sql-dialect="postgresql"` 的sql围栏（按PostgreSQL检查表与列注释）；不连接数据库，也不自动扫描裸.sql文件。交付前解决有效ERROR，不用scan-only退出码声称完整交付通过。

| 编号 | 级别 | 覆盖 |
| --- | --- | --- |
| SQL201 | ERROR | MySQL `CREATE TABLE`/表级`COMMENT`或PostgreSQL `CREATE TABLE`+`COMMENT ON TABLE`缺少中文注释，或显式修改表注释为非中文／空值 |
| SQL202 | ERROR | MySQL显式建表列/常见ALTER列或PostgreSQL `CREATE TABLE`/`ALTER TABLE ... ADD [COLUMN]`缺少中文`COMMENT`（PostgreSQL通过`COMMENT ON COLUMN`核对）；不把约束和索引当字段 |
| SQL203 | ERROR | 仅MySQL生效：新建库／表未显式声明utf8mb4和utf8mb4_unicode_ci，或显式字符设置与之不同 |
| SQL204 | WARN | CREATE TABLE LIKE/AS SELECT等间接表结构、缺失或未闭合的表结构；须人工核对最终元数据，不因未发现ERROR就放行 |

检查会区分字符串、反引号／双引号标识符、源码注释和嵌套括号，避免把默认字符串或索引注释当作字段／表COMMENT。它不执行SQL、不判断完整语法，不解析存储过程、执行注释、动态SQL或跨围栏补注释的数据流；复杂生成列、分区表、间接建表、已有库默认值和中文注释是否准确仍须人工核对。未命中不能证明真实数据库结构符合规范。

sqlite/sqlserver/oracle等专用语言围栏不套上述检查；postgresql/postgres/pgsql围栏自动执行PostgreSQL `SQL201`/`SQL202`/`SQL204` 检查（不套MySQL `SQL203`）。通用sql围栏用于其他已定方言时，可在紧邻的一块前标注 `<!-- formal-docs: sql-dialect="postgresql" reason="PG语法示例" -->`（或 `sqlite` 等）；mysql围栏始终按MySQL检查，postgresql等围栏始终按PostgreSQL检查。原因须非空且说明所用方言，不设字数门槛，不跨其他围栏或正文生效。

明确反例或局部受限片段，可用 `<!-- formal-docs: sql-gate-ignore rules="SQL201,SQL202,SQL203" reason="旧建表语句对照" -->`。只作用于紧接的一块、列出的规则，并输出INFO；原因须非空且具体，不设字数门槛，理由是否成立仍须人工核对，不允许全局关闭或批量豁免主线。
