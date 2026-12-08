# 可丢弃数据库：版本切换、回退与资料权限验证

基线 `2a340a2`。零模型/Embedding调用、零新增费用，剩余授权0.6030635元不变。生产候选解析仍关闭；没有启动业务worker、迁移业务库或重建用户资料。

## 数据库范围与真实结果

在现有PostgreSQL 16/pgvector服务上独立创建 `goal95_adapter_rollback_20261007`，从空库执行Alembic 0001至0030，再运行 `tests/test_material_index_postgres.py`。这是合成资料的业务服务/数据库集成测试，不是真实PDF的在线语义验收。

首次2项测试结果为1 failed、1 passed：新版本事务测试通过，但长Markdown测试因本机缺少NLTK punkt_tab/averaged_perceptron_tagger_eng失败。Unstructured试图下载资源，代理安全校验拒绝，最终抛出ParserDependencyError。没有禁用SSRF检查或开启代理绕过；finally已删除首次测试库。

从既有解析镜像的 `/usr/local/share/nltk_data` 导出已安装离线资源，设置测试进程NLTK_DATA指向 `tmp/goal95-adapter-nltk-20261007`。用于复制的临时容器未运行、没有网络或业务卷，复制后删除。另指定全新pytest临时目录及独立缓存，避免首次缓存ACL警告。保留离线资源目录供后续重现，未修改全局NLTK配置。

重新创建同名空库并重新迁移，最终 **2 passed，12.82秒**；资料索引任务/解析适配器/引用专项另有 **125 passed，4.22秒**。Ruff、diff通过。结束后DROP DATABASE成功，独立查询pg_database确认同名库数量0，临时导出容器无遗留。没有将首次失败记作通过。

## 长资料重建与权限

原有数据库测试使用超过10万字符的合成Markdown，通过真实适配器和worker函数验证：

- 旧上传重建排队最多10份，同一幂等键不重复排队。
- 标记重建超时失败后，旧预览仍为parsed，旧当前知识版本仍存在；显式重试后完整解析产物入存储，预览仍限制为10万字符。
- 后续索引读取完整缓存；将再次extract_document设为必失败，重复索引仍成功，证明不是再次解析。
- 最后章节的独特文本可检索，并保留section:2定位；同一内容重复索引不新增版本。
- 跨账号项目零召回。本轮新增同一所有者另一个未关联项目的断言，也零召回。
- 删除资料后解析产物文件消失，后续检索零召回。

该测试的最初失败发生在解析环节，并非权限或事务失败；只有最终完整通过后才报告以上验证。

## 新增跨连接事务观察

`test_staged_version_and_failed_publication_keep_old_citation_rows` 使用独立SQL连接观察可见性，而非只检查ORM内存状态：

1. 发布旧版并提交，检索只返回旧版。
2. 新版插入第一个片段后，第二片段缺content触发KeyError；回滚后半成品版本不存在，旧版仍可检索。
3. 完整新版仅stage并提交，检索仍返回旧版。
4. 事务内切换当前版本但尚未提交时，另一个连接仍返回旧版；回滚后仍旧版。
5. 再次切换并提交，另一个连接才返回新版。
6. 旧版虽非current，旧版本ID关联的正文、locator记录仍与原值一致；以ID保留历史页引用的数据基础，但不是已经测试了前端所有旧引用解析接口。
7. 同版本同内容再次索引为幂等no-op；尝试以旧版本名覆盖不同正文被拒绝，新版仍可检索。

用builtin合成来源隔离版本事务测试，approved是夹具状态，不是假装真实外部来源已获人工审核。Embedding函数在该测试中设为调用即失败，allow_embedding=False；重建测试同样断言没有调用Embedding。

## 复现与尚未完成

测试文件要求显式 `EDUFLOW_TEST_DATABASE_URL` 和 `EDUFLOW_TEST_DB_DISPOSABLE=1`，否则跳过。应始终新建可丢弃空库、迁移后运行，不能指向业务库；本轮私有执行器 `tmp/pdfs/run_goal95_adapter_db_20261007.py` 从已有配置派生独立数据库名，连接凭据只经进程环境传递，不打印。运行命令：

```text
python -X utf8 tmp/pdfs/run_goal95_adapter_db_20261007.py
```

首次临时目录与最终目录分别为 `tmp/goal95-adapter-db-pytest-20261007`、`tmp/goal95-adapter-db-pytest-final-20261007`。重跑应更换basetemp名称，保留既有失败证据，勿覆盖或递归清理用户目录。

仍需实际候选PDF解析产物经对象存储SHA交接进入可丢弃数据库的验证，以及新解析版本的正式集成/发布路径。本轮没有证明候选解析已发布，也没有真实PDF新旧索引在线模型对照。原完整回归79/93=84.95%引用正确率未变；真实逐句审核、足量去重事实和未见资料验收仍待完成。95%目标保持active。
