# 青禾公益讲堂双语讲解服务

资料组交来中文、英文讲词及稿源。编稿员区分同文异句，值班员发行并维护场次表，两席提交领播单，活动负责人凭固定收场件核对听众实际听到的讲解。服务用 SQLite 保存逻辑出声，无需音频设备。

## 运行

需要 Python 3.11 标准库。从项目根目录执行：

```sh
python3 -B -m dispatch.queries serve --data-dir ./lecture-data --port 8765
python3 -B check_project.py
python3 -B -m dispatch.queries demo
```

控制台物化时提供 `check_project.py`。也可用 `python3 -B -m unittest discover -s tests -t . -p 'test_*.py'` 直接运行同一套回归。服务监听 `127.0.0.1`。端口可以传 `0`，启动时首行 JSON 会给出实际端口。数据目录下的 `editorial.sqlite3` 和 `floor.sqlite3` 分别保存版务和现场。再次启动沿用原数据。demo 自行启动实际 HTTP 服务并将样例写入临时目录，按样例预期检查校样下游和实播收场。

## HTTP 接口

POST 使用 JSON 对象，GET 使用查询参数。下表中的标识均是非空字符串。配对表 `pairs` 是两句号数组的列表，校样及正式表输出按中文句号、英文句号排序。任一候选句最多出现一次，配对方向按语言归一化。文档示例中的同名稿源位置可重复使用。

| 请求 | 参数 | 结果 |
| --- | --- | --- |
| POST `/lines` | `line_id`, `language` (`zh` 或 `en`), `text`, `source` (`document` 和 `locator`) | 当前句件的新修订，含完整来源 |
| POST `/proof` | `proof_id`, `pairs` | 冻结两语稿次的校样 |
| POST `/release` | `session_id`, `proof_id` | 以指定校样发行，重复发行同一校样返回当前确认表 |
| GET `/release` | `session_id` | 当前确认表 |
| POST `/open` | `session_id` | 开场并返回按语言排序的 `seats` 待播候选，重复开场保留现场 |
| POST `/cue` | `session_id`, `cue_id`, `language`, `line_id` | 原参绑定的领播单，含签发时的完整配对 |
| POST `/play` | `session_id`, `cue_id`, `line_id`，可选 `language` | `played`、`unplayed` 或 `pending`，已播含实际句、配对、序号和首执号 |
| GET `/result` | `session_id`, `cue_id` | 查询原单，可能为 `issued`、`pending`、`played`、`unplayed` 或 HTTP 404 `unknown` |
| POST `/correct` | `session_id`, `correction_id`, `pairs` | 每个变动组的 `kept`、`applied` 或 `pending`，以及该组当前正式配对 |
| GET `/actuals` | `session_id` | 已开场场次的实际出声流水，按场内整数播序 |
| POST `/close` | `session_id` | 固定收场件，含 `archive_id`、`session_id` 和 `actuals`；同场重结返回原件 |
| GET `/archive` | `archive_id` | 凭原件号复领固定收场件 |

合法请求通常返回 HTTP 200，包含业务待查与确定未播。输入非法返回 HTTP 400，资源未知返回 HTTP 404，状态或原参冲突返回 HTTP 409。错误结果含稳定的 `error` 字段。校样号、勘误号和领播号重投时须使用初次参数，配对列表按原数组比较。领播号全库绑定至一个场次，勘误号按场次绑定。`pair_id` 为不透明的配对实例标识。`receipt_id` 沿用该次实播的领播号，`archive_id` 沿用场次号。稿次和场内实播序号从 1 开始。

## 值班时的行为

开场按校样快照装载两语讲词。任一侧先实际出声就固定整对，两侧各有一次出声资格。对同侧已领出的两张不同单只兑现第一张。对旧单的迟到投递按其签发配对核对。实播成功或确定未播后，原号一直返回同一结局。查询已投待查的原号可以核回现场结局，重投原单亦可续办。

勘误接受完整候选表。未变成员的配对保留其发行稿次，新组成的配对冻结提交时的稿次。同一变动组内，旧配对和候选配对通过共用句号相连。组内已有实际出声便保留旧对，否则可以换配。现场已换配时，对应旧单失去首次出声资格。组的结果待查时，版务继续显示该组的最后确认表，独立组可先确认。以同场原勘误号及原表重投即可核回结果。每场同时受理一笔在办勘误。

收场只把实际出声编入固定件，顺序以实际整数播序为准，并从冻结修订查回稿源。仍有已投未核的领播或待核的勘误时返回冲突，核实后可再次收场。仅已领取的单不阻拦收场。无实播的场次可以封存空明细，后续改稿和服务重启均保留已封存的原件。
