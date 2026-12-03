# 中文自然表达与顺句审查

用于排查中文技术文档中的句式 AI 味、英文直译腔、逻辑语感偏差与搭配硬伤；默认以人工自查为主，跨模型外部 CLI 盲审仅在用户明确要求或已授权时按需启用。

## 适用范围与边界

- **单一归属**：本文件只处理**句式自然度、英文直译腔、逻辑语感与搭配硬伤**，以及可选外部顺句 CLI 的调用细则。
- **关联入口**：词条级禁用词、口播腔、空话评价与排版见[禁用词与替换表](banned-phrases.md)；[开头入口](structure-template.md#开头的读者入口)、[证据性质](structure-template.md#场景与结果的证据性质)、[段落职责与局部修订](structure-template.md#技术说明与局部修订)、[通读与回读](structure-template.md#通读与可读性复核)按对应小节读取；双轮跨模型审稿分工与权限见[复审流程](review-loop.md#双轮跨模型盲审分工可选)。

## 人工自查清单

**改写红线（先守后改）**：
- 保留原义、技术限定词、成立条件、否定与版本／环境边界；有定义或确定代码支持时，不机械弱化成「可能 / 未必」。
- 保留「函数返回……」「脚本报 ERROR」等主体真实执行该动作的技术主语。
- 局部修订边界与改后回读范围遵循[结构参考](structure-template.md#技术说明与局部修订)；下方示例均为**语境复核线索**，不凭命中字面机械必改。

### 1. 开头、称呼与合稿衔接

- **避免同义双起手，场景动作补真实动机**：不要先泛泛铺垫「平时……往往会碰壁」，再另起一句「假设你在……」重复开场。不强制每篇都用场景开头；若用场景开头，合并为一次具体起手并交代合理动机（如「假设团队准备发版，但忘记了流程细节，于是直接去问大模型……」）。
- **业务称呼前后统一**：同一对象在同语境下不无故改称（如语料已定为「规范文档」就不混称「笔记」）；切换到读者个人资料等新对象时先显式交代再换称呼。
- **多处局部润色后防缝合悬空指代**：合并多方修改后从头顺读整段，优先修复悬空指代（如前文未提问题却冒出「把这个问题抛给大模型」）与断层衔接；仅在整段句间割裂时才整段重写，再按[通读与回读](structure-template.md#通读与可读性复核)复核前后段。

### 2. 英文直译腔与生硬用词

- **英文动词与短语直译**（换成中文自然表达，同时保持原有衡量维度与确定性）：

| 英文原意 | 典型直译腔 | 地道中文参考 |
| --- | --- | --- |
| `grows` | 项目长到多大 | 项目规模变大 / 越做越大 |
| `walk through` | 走一遍代码流程 | 过一遍流程 |
| `slip back into` | 滑回自由发挥 | 又开始自由发挥 |
| `experience this thing` | 感受……这件事 | 体会一下……是什么意思 |
| `respect the structure` | 尊重文档原本的结构 | 沿用文档原有的结构 |
| `real projects will...` | 真实项目会…… | 实际项目中会…… / 通常会……（按原文确定性保留） |

- **避伪接地气词与陈词混搭**：不用「攒规范 / 攒笔记」「压根」「齐活」「掀开核心面纱」等生硬口语或套话，改为「沉淀下来的规范 / 平时记的笔记」「根本」「凑齐 / 准备就绪」「看清背后的原理」。
- **避后端压缩词，写清动作与结果**：面向新手教程少用未就近解释的后端缩写词（如「原子替换 / 落盘 / 透传 / 二次幂等 / 合并语义 / 图拓扑」），改写为具体动作与防护效果（如「先写临时文件再一次性替换，防中断留半截损坏 JSON」「写入本地文件」「原样返回」「重复执行不重复计费」「按字段合并旧值」「原有节点顺序」）。

### 3. 逻辑表达与口径一致

- **防过度拟人**：不把模型输出写成不可证实的内心认知（「读完确认后才选择拒答」「忘了标编号」「忍不住自由发挥」），改陈述可观察的输入与结果（「参考片段里没有该信息，模型按要求给出了拒答」「模型没有标出任何编号」「模型又开始自由发挥」）。
- **边界概括慎用易说反成语**：概括校验或防护能力时，用直白限定句说清拦什么、放什么（不把「仅拦未传入编号」误写成「拦住张冠李戴的假编号」，直写「只能发现回答中出现了本次未传入的片段编号」）。
- **数字与时间口径对齐**：核对小标题、正文、流程图、代码块与结尾的步骤数、行数范围（局部增量与完整文件行数须各自标明口径）；检查同一场景的时间词是否矛盾（如非周五却同时写「今天」与「周五下午」时删去冗余时间词）。
- **收紧无依据断言与不对等比较**：缺少充分依据时收紧绝对断言（「不会正好说出」→「未必会说出」）；对比或对齐两端保持同类对象（「让文档内容与下一节保持一致」→「让示例恢复原状，方便继续下一节」）。

### 4. 搭配、括号与断句硬伤

| 类别 | 典型复核线索 | 处理原则 |
| --- | --- | --- |
| 伪并列 | 「攒了一堆团队规范或个人笔记」 | 拆开并列或换动词，确保动词对每个宾语都自然成立 |
| 近义词撞车 / 短距同字绕口 | 「随手问」紧接「随口问」；「把分工分清楚」「切分是否切散」；单句连用 4 个「接近」 | 换角度表述或合并删重（如「理清各自职责」「是否把完整意思切碎」） |
| 量词与主谓动宾错配 | 「一家团队」「三道问题」（非习题语境）、「`sorted()` 读取目录」「结果都会打印……」「第一题能找到原句」 | 核对量词并只修主语未真实执行动作的错配（如「一个团队」「三个问题」「按文件名排序后读取」「终端都会打印出……」「第一个问题能在原文里找到对应句子」） |
| 长括号插入语劈开主干 | 主谓之间夹 20 字以上括注（常见于 `which ...` 从句硬译） | 拆成独立短句或挪到句末补充，保持主干顺读 |
| 括号举例语法层级混用 | `拿问句里的词（如 find_by_keyword("上线")）` | 括号内举例与前文中心词保持同一层级（如「拿问句里的词（如「上线」）」或「调用检索函数（如 `find_by_keyword("上线")`）」） |
| 断句歧义 / 易混术语 | 「要求标注出处与依据不足时拒答」「没写到时」；用「模型微调」指代「模型版本不同」 | 用标点或拆句明确边界；回到技术事实核对术语 |

## 可选跨模型独立顺句 SOP

仅在用户明确要求或已授权将正文交给外部模型 CLI 做独立语感盲审时启用；默认首选 `opencode run -m opencode-go/kimi-k3.1-pro`（日常单节顺句不传 `--variant` 走默认或用 `--variant low`；选题/大纲/方案评审及超长旗舰终稿按需加 `--variant high`），`dsh --profile headless` 作备选。

### 首选：`opencode run`（Windows 非交互避坑）

- **参数语义**：`--pure` 关闭外部插件，`--dir <唯一空目录>` 避开当前项目目录及项目级 `AGENTS.md`（不承诺屏蔽全局规则；每次创建唯一空目录，避免复用残留文件目录）。
- **3 条 Windows 必避坑点**：
  1. **提示词放在 `-f <文件路径>` 之前**：`-f` 是数组参数，放前面会吞掉后续参数；
  2. **非 TTY 且保持打开的 stdin 需提供 EOF**：无管道输入时用 `cmd /c "... < NUL"` 闭流，否则非交互进程会持续等待 stdin 到 EOF；
  3. **勿向 `cmd /c` 传多行提示词，且 Python 直调须定位原生 `.exe`**：`cmd /c` 遇换行即截断；而 npm 安装的 OpenCode 在 PATH 中通常是 `opencode.cmd`，Python `subprocess.run(["opencode", ...])`（无 `shell=True`）会报 `WinError 2`，须指向定位到的原生 `opencode.exe` 绝对路径。

```powershell
# 单行提示词：新建唯一空目录并通过 cmd /c + < NUL 闭流（提示词必须在 -f 之前；方案评审或超长终稿可加 --variant high）
$cleanDir = Join-Path $env:TEMP ("opencode-blind-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $cleanDir | Out-Null
try {
    cmd /c "opencode run -m opencode-go/kimi-k3.1-pro --pure --dir `"$cleanDir`" `"用纯读者视角审查附件中文表达与逻辑语感，保留「……」与加粗和代码，分A类必改和B类润色逐条输出，无问题写无此类问题`" -f `"D:\abs\path\note.md`" < NUL"
} finally {
    Remove-Item -Recurse -Force $cleanDir -ErrorAction SilentlyContinue
}
```

```python
# 多行模板：使用已定位的原生 opencode.exe 绝对路径 + 参数数组并关闭 stdin，避免 cmd /c 换行截断与 WinError 2
import subprocess, tempfile
opencode_exe = r"C:\path\to\native\opencode.exe"
prompt_text = open(r"D:\abs\path\fluency-prompt.txt", encoding="utf-8").read()
note_path = r"D:\abs\path\note.md"
with tempfile.TemporaryDirectory(prefix="opencode-blind-") as clean_dir:
    subprocess.run(
        [opencode_exe, "run", "-m", "opencode-go/kimi-k3.1-pro",
         "--pure", "--dir", clean_dir, prompt_text, "-f", note_path],
        stdin=subprocess.DEVNULL, check=True,
    )
```

### 备选：`dsh`（DeepSeek Harness）PowerShell 管道示例

优先使用 PowerShell 7（默认 UTF-8 出站管道）；在 Windows PowerShell 5.1 下须显式设置并恢复 `$OutputEncoding`，否则中文经管道传出会乱码。只读审稿在工具层禁写时显式加 `--permission-mode read-only`：

```powershell
# <dsh-cmd> 替换为本机 dsh 可执行路径；新建唯一空目录，确保 UTF-8 管道输出
$cleanDir = Join-Path $env:TEMP ("dsh-blind-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $cleanDir | Out-Null
$promptText = Get-Content -Raw -Encoding utf8 "D:\abs\path\fluency-prompt.txt"
$body = Get-Content -Raw -Encoding utf8 "D:\abs\path\note.md"
$prevOutEnc = $OutputEncoding
Push-Location $cleanDir
try {
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    ($promptText + "`n`n--- 待审正文 ---`n" + $body) | & "<dsh-cmd>" --profile headless --permission-mode read-only --approval-policy never -
} finally {
    $OutputEncoding = $prevOutEnc
    Pop-Location
    Remove-Item -Recurse -Force $cleanDir -ErrorAction SilentlyContinue
}
```

### 执行规范与主控裁决

1. **每篇独立上下文**：不把多篇拼在同一次提示中合审；批量时可串行或限并发，避免配额冲突。
2. **纯读者视角 + A/B 两级输出**：不向顺句模型塞整套 `formal-docs` 规则包袱，Prompt 不写「不要吹毛求疵」，并允许某栏无问题时写「无此类问题」。面向新手教程送 Kimi 顺句时，Prompt 人设应设为「刚学完语言基础、不熟悉后端黑话的新手读者」（而非「普通开发者」），并显式要求挑出未解释的后端压缩词展开成直白动作，同时保留代码标识符与技术边界。
3. **主控裁决与只读分支**：盲审意见须由主控按 `formal-docs` 逐条筛选，**与 Skill 冲突或误删技术限定词的建议一律不采纳**。明确只报告／未授权修改时停在主控核实后的 A/B 问题清单，不改原稿。
4. **已授权改稿后机械复核**：回到技能目录（或用脚本绝对路径）运行 `python scripts/verify_doc.py <绝对路径> --draft`，修复机械 `ERROR`，并**人工审阅 `WARN` 输出与回读改句**（口播词如「来看 / 看一下 / 其实」仅报 `WARN` 不阻断退出码，且默认词表未收录「看看」，不可仅凭退出码 0 放行）。

### 可复用独立顺句 Prompt 模板

`opencode run` 通过 `-f <单篇路径>` 挂载正文；`dsh` 按上方管道示例在模板后拼接单篇正文传入 stdin：

```text
请以资深中文技术文档编辑的身份，用纯读者视角只审阅单篇中文技术文档的表达自然度、逻辑语感与可读性，不要调用工具，不要改写整篇，只输出逐条审阅清单。

重点细审 4 个维度：
1. 开头与衔接：是否有同义双起手、场景动作缺少真实动机、主语跳换、悬空指代或业务称呼前后不统一；
2. 直译腔与用词：英文动词／短语直译、which 从句硬译成长括号、生硬伪接地气词或套话；
3. 逻辑与口径：过度拟人写模型内心认知、易说反的成语概括、无依据绝对断言、时间跳脱、不对等比较、步骤数与行数口径前后冲突；
4. 搭配与断句：伪并列、相邻近义词撞车、短距同字绕口、量词与主谓动宾错配、括号举例语法层级混用、断句歧义与易混技术术语。

格式与技术边界（必须遵守）：
- 原样保留直角引号「……」、**加粗**、`行内代码` 与代码块，不对格式符号和代码本身提意见；
- 严禁为追求顺口删减技术限定词、成立条件、版本／环境边界或因果前提；
- 不引入「来看」「看看」「其实」「咱们」「大家」等口播腔。

请按以下两级分类输出，每条给出【原文片段】【问题】【建议改法】；某类确实没有问题时直接写「无此类问题」：
- A 类｜明显别扭（必改）
- B 类｜轻度顺句（建议润色）
```
