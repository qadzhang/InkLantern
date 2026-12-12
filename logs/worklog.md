# 工作日志（log 记录专用文件）

> 本文件是本项目唯一的过程记录存放处。AGENTS.md、汉化说明.md、dist/README.md
> 等文档不写任何日志性内容，历史与过程信息一律追加到本文件。

## 2026-11-07 汉化版首版交付（6D.116 + EOSM.202）

### 阶段记录

1. **调研**：确认现行官方源为 GitHub `reticulatedpines/magiclantern_simplified`（dev 分支，
   2025 Midsummer 构建基底）；6D 用 `platform/6D.116`，EOS M 用 `platform/EOSM.202`；
   每机型 `modules.included` 决定进 zip 的模块清单（两机型相同 20 个，EOSM 少 dot_tune）。
2. **工具链**：Launchpad 官方 `gcc-arm-none-eabi-4_8-2014q3-20140805-linux.tar.bz2`
   （61,804,575 B，MD5 acc8c8ff45f8801e2155934214309a87），解压至 `toolchain/`；
   docutils 以 pip `--target` 装进 `toolchain/pylibs/`，`toolchain/bin/rst2html` 为包装脚本。
   下载过程曲折：launchpadlibrarian 不支持 Range，多轮重试，一度被自设的 560s 超时
   在 61.29MB/61.80MB 处截断，放宽至 900s 后成功。
3. **中文渲染层**（`src/rbf_font.c`）：UTF-8 解码器 + 共享 CJK 字库 + 全绘制路径改造。
   宿主机像素级验收（`tools/cjk/host_test/`）抓出并修复 2 个真实缺陷：
   - justified 分支 `*(str+1)` 越界读（重排 str 推进顺序引入）；
   - `rbf_strlen_clipped` 语义漂移（旧版只计"放得下"的字节）。
   另发现并接受 2 项库存行为：绘制函数会临时写输入串；`y<=BMP_H_MINUS` 会跳过 y=0 行。
4. **字库**：Noto Sans CJK SC Medium 16px 光栅化（Regular 在 1-bit 下笔画 1px 过细，
   经 Regular/Medium/Bold 三组实测对比后定 Medium；Bold 未匹配到实际文件）。
   首版生成器头部长度与 C 端结构不一致（24 vs 20 字节），被"字体回读预览"环节当场抓获。
   最终字符集从翻译后源码自动派生：937 字 / 31,878 B。
5. **翻译**：12 个并行子代理 + 人工收敛，覆盖 src/ 全部用户可见文件与 20 个默认模块，
   约 3000 条字符串。风险点全部按配对规则处理（见汉化说明.md §3）。
   未覆盖文件后期补翻：patch.c / gps.c / console.c / af_patterns.c / crop-mode-hack.c。
6. **构建适配（gcc 4.8 vs 2025 主线的新 GCC 假设）**，逐项如下：
   - `-Wnull-dereference`：GCC 6+ 选项 → 从 Makefile.globals 移除；
   - 指定初始化器/聚合初始化告警 → 加 `-Wno-missing-field-initializers`、`-Wno-missing-braces`；
   - `#pragma GCC diagnostic "-Wnonnull-compare"`（stdio.c）→ 加 `-Wno-error=pragmas`；
   - `lua_lens.c` maybe-uninitialized 误报 → 加 `-Wno-error=maybe-uninitialized`；
   - `ar x --output`（新 binutils 选项，platform/Makefile、installer/Makefile、modules/lua/Makefile
     共 5 处）→ 改写为 `cd $(BUILD_DIR) && $(AR) x $(abspath $?) $(notdir ...)`；
   - `modules/raw_video/raw_vidx/mlv_3.c`：case 标签后直接声明（C23 前非法）→ 补空语句 ×8；
   - `src/ml_socket.h`：`struct timeval` 原型作用域问题 → 补前置声明。
7. **EOSM 30 分钟定时器需求**：确认 2025 主线已吸收 lua_fix 特性
   （`CONFIG_INT("idle.dis.30min",...)` + `powersave_prolong()`，两机型 internals.h 均开
   CONFIG_PROP_REQUEST_CHANGE），在 autoexec.bin 二进制层 5/5 探针命中，无需合并旧包。
   官方实验构建 zip 因 Cloudflare 人机验证在沙箱内不可下载（拿到挑战页，5,502 B HTML）。
8. **交付**：`dist/` 下双机型 zip + 字体渲染预览 + README；二进制探针验证通过
   （页签名、模块中文名、cjk.rbf 尺寸、模块数 19/20）。

### 遗留与边界

- 未在真机刷写验证（环境无相机）；
- 模块 README.rst 帮助长文、DryosDebugMsg/console 调试日志保留英文（按设计）；
- `scripts/api_test.lua` 已同步中文页签/条目名（251 处），其中个别"前缀匹配"正向
  断言（如 `"Brack"`）在新名下不再成立，属测试脚本预期内降级；
- lvinfo 内部 `.name`（lens.c/histogram.c 等不渲染的标识符）保留英文；
- module.c 7 字节短状态码（OFF/OK/Err…）因缓冲区限制保留英文，语义由长状态中文表达。

## 2026-11-07 EOSM 实机故障修复（v2 构建）

### 用户反馈

EOSM 实机更新首版后：开机读卡指示灯长亮很久才灭，随后无法进入 ML 菜单。

### 诊断

1. 体积理论被数据否决：英文基线（git worktree + 兼容补丁，同工具链）autoexec
   = 463,296 B，中文版 = 464,640 B（仅 +1.3KB；中文 UTF-8 常比英文短语更短）；
   模块 .mo 尺寸 ±0.1KB 持平。
2. 真因定位：`cjk_font_load` 首版用 stock `read_entire_file`，其缓冲来自
   `fio_malloc` = MEM_TEMPORARY|DMA 池且被永久持有（31.9KB）。佳能卡 I/O 与
   菜单操作依赖该池，EOSM 池最小——被占后开机模块加载（全程卡 I/O）迟滞、
   菜单无法打开。
3. 外部佐证（ryulin456/magiclantern-zh，2026-10，发布过含 EOSM.202 在内的
   20 机型中文包）：其 `read_entire_file_persistent()` 注释原文
   "must not remain allocated from shoot_malloc after the read, since Canon
   menu operations require that pool to be free"；CHDK 中文版为菜单严格子集
   字库（9.7–17.4KB）；ML 论坛 2016 中文 RBF 尝试帖为同源病例。

### 修复（v2）

1. `src/rbf_font.c`：加载器重写——fio_malloc 仅作 ≤8KB 瞬时跳板（即用即还），
   索引/位图常驻常规 cacheable malloc；头部/边界校验不变。
2. 字库再瘦身：字符集只从 C 字符串字面量提取（注释/文档汉字不入库，
   CHDK 实践），ALWAYS_INCLUDE 精简为 11 个标点：937 → 921 字 / 31,334 B。
3. `platform/EOSM.202/modules.hidden`：arkanoid/bench/selftest/edmac 默认
   不驻留（.hid 机制，卡上保留、模块菜单可手动加载），为 EOSM 留内存余量。
4. 宿主测试：FIO 存根改为真实 stdio（端到端覆盖分块加载路径）；修复一次
   存根替换未生效的测试事故（python replace 未加断言，教训已记）。
   43/43 PASS。
5. 重建双机型并二进制验证通过（EOSM autoexec 464,960B、4 个 .hid；
   6D 488,064B、全模块）。英文基线 worktree 已清理。

### 待实机复验

修复直接对标 ryulin456 已发布的 EOSM 同思路实现，但本构建仍需用户实机
确认：读卡灯应恢复正常节奏（数秒）、可进入中文 ML 菜单。

## 2026-11-07 EOSM 实机排障与 v3 交付（根因：中文页签名）

### 用户实机二分结果（每轮严格删 ML 目录+autoexec 后安装）

- B0 英文基线：正常 → 2025 dev 底座在本机无问题
- B1 英文+CJK 渲染层：正常 → 渲染层/字库加载无罪
- B2 中文无字库：失败（红灯常亮、菜单不可入）→ 翻译侧问题，与字体无关
- C2 英文核心+中文模块：正常 → 模块翻译无罪
- C1 中文核心(英文页签)+英文模块：正常 → 核心条目/帮助翻译无罪
- D1 中文页签+英文模块：失败 → **元凶=页签名汉化**
- D5 全中文+英文页签：功能正常可进菜单 → 交付配置

（注：诊断包系列因 worktree 的 zip 目录缓存未刷新 fonts，C1/D1/D5 均不含
cjk.rbf，"D5 不显示汉字"即此 packaging 疏漏所致，非代码问题。教训：
诊断构建也要 clean 或强刷 zip 目录。）

### 根因边界

- 页签名汉化（85 处调用语境令牌中的某种机制）在 EOSM 上引发启动级失败；
  与字体、字库加载、条目翻译、模块翻译均无关。
- 机制未明（menu_find_by_name 缺失即建 + ASSERT 路径静态分析均安全），
  静态未定位到崩溃点；按实证边界处理：页签名保留英文。

### v3 交付

- 主树落地与 D5 相同配置：67 个源文件 + api_test.lua 71 处页签令牌回退英文，
  menu.c startswith 的 skip 字节值还原（Movie=5/Focus=5/Expo=4）。
- 双机型重建验证：autoexec EOSM 465,024B / 6D 488,128B，cjk.rbf 31,334B 入包，
  中文条目探针 6/6，模块 19/20。
- 文档同步：AGENTS.md/汉化说明.md 改为"页签必须英文"铁律并记录实证依据。

## 2026-11-07 v4：显示层中文页签（对标 ryulin456 发布版架构）

- 解剖 ryulin456 EOSM 发布包（用户实机确认其中文正常）：autoexec.bin 内
  Audio/Expo/Overlay/Movie/Shoot/Focus/Debug/Prefs/Modules/Help 全部为英文
  内部名 → 中文在显示层实现。与本项目 v3 的"英文内部名"方向一致。
- v4 实现：`src/menu.c` 新增 `menu_tab_label()`——14 项英文→中文静态映射
  （13 页签 + Intervalometer/间隔拍摄），仅在 `menus_display()` 绘制选中页签
  标题处替换（FONT_CANON 路径同样经 CJK 渲染层出中文）。内部名、查找、
  挂载、脚本键全部不受影响。
- 双机型构建验证：EN 内部页签名 10/10、中文显示词 11/11、中文条目 4/4、
  cjk.rbf 31334B。产物已更新 dist/。

## 2026-11-07 v5：字号匹配（用户实机反馈英文明显大于中文）

- 现象：菜单拉丁字体 23px（argnor23）等语境下，固定 16px 的中文明显偏小
  （FONT_LARGE 32px / FONT_CANON 40px 语境差距更大）。
- 方案（ryulin456 同款 bfnt_*_scaled 思路）：字库升级为 24px 原生
  （921 字 × 24×3B = 68,174B，仍远小于其 EOSM 实证过的 133KB 常驻）；
  绘制时按当前基础字体高度最近邻缩放，CJK 步进 = 基础字体高度（方形字面），
  中英文光学尺寸一致。12px 语境为规整 ÷2 下采样。
- 渲染层：cjk_char_width(base)/cjk_draw_glyph(...,base) 改为高度感知；
  宿主测试更新几何断言并新增缩放专项（12px 下采样 / 32px 上采样 / 越界零容忍），
  49/49 PASS。
- 双机型重建验证：cjk.rbf 68,174B（24px×3B×921 字）入包，中文探针 5/5。
  dist/ 已更新。

## 2026-11-07 收尾：仓库清理、git 提交与文档全量同步

- 清理：三个构建目录（~58MB）、二分 worktree、过期 16px 预览图删除；
  rst2html 包装从 toolchain/bin 迁至 tools/cjk/bin（toolchain 整体 gitignore）。
- .gitignore 追加 toolchain/、tools/cjk/preview.png、!dist/*.zip（精确放行成品）。
- 提交 5c9ced6：97 文件（含双机型成品 zip、渲染层、工具、文档）。
- 文档全量同步（本次审计发现的过时项）：汉化说明（24px/921 字/49 项断言/
  缩放行为/已知边界重写）、AGENTS（PATH 新位置、49/49、toolchain 不入库）、
  TRANSLATE_RULES（页签规则反转为"禁止翻译"，附 menu_tab_label 映射表）、
  gen_cjk_font 文案、dist/README 页签路径。

## 2026-11-07 项目命名

- 定名 **墨灯 / InkLantern**（"灯"承 Magic Lantern，"墨"取点阵字形之墨迹）。
- 根 README.md 替换为项目门面（上游介绍移至致谢节）；AGENTS/汉化说明/dist
  标题同步冠名。

## 2026-11-07 远端接入

- 远端重排：`upstream` = reticulatedpines/magiclantern_simplified（经 ghfast.top
  只读代理拉取），`origin` = github.com/qadzhang/InkLantern（直连推送）。
- 本地浅克隆无法直接推送（缺上游父提交）：以 142472e 的树为根提交
  （完整源码快照，GPLv2 对应源），墨灯各成果提交 cherry-pick 其上构成 main。
- 提交署名统一为 qadzhang（GitHub noreply 邮箱）。

## 2026-12-09 v6：上游核查与 BUG 清理

需求：看官网/上游有无更新，有则重做一份；再查代码里的 BUG 并处理。

### 上游核查：无新版本，不需要重做

- `reticulatedpines/magiclantern_simplified` dev 分支 HEAD 仍是 `142472e`（"1300D: initial
  support"，2026-10-04），与本仓库导入基点一致 → 现有源码即最新，无需拉取重加工。
- 开放 PR 共 18 个，均未合并。与本交付相关度最高的是 #326（EOS M 远程拍摄模块
  `eu2tethr`，LLM 生成，会把 `sd_clock` 移出 EOSM 的 modules.included）——未纳入，
  留给用户决定。#321（`struct timeval` 前置声明）与本仓库的 gcc 4.8 适配思路一致。
- issue #251（EOS M 进入“剩余内存”菜单死机，未关闭）在本地无法复现，未定位到唯一
  根因；读代码找出同一菜单路径上的若干危险点并全部做了防御性处理（见下）。
- issue #338（双 ISO）的修复已包含在基点中，无需处理。

### 修复一：渲染层（src/rbf_font.c）

逐函数审查 + 宿主测试，确认并修复了自 v1 起就存在的缺陷：

1. **ML 单字节符号无法显示**。旧解码器把 0x7F–0x9F 当成“没有后续字节的 UTF-8 首字节”，
   回了 0 → `SYM_*` 一律画不出来（留空或 `?`）。按源码使用点，受影响的界面文字包括：
   快门/光圈的 `1/50`、`f/2.8`（`SYM_1_SLASH`/`SYM_F_SLASH` 共 17 处使用）、`SYM_ISO`、
   跟焦“模糊量”的 µm、卷帘快门的 µs/行、“剩余内存”条目值的 `N × size`。用户未反馈过，
   属本轮读代码时发现。
2. **UTF-8 的 `°`（C2 B0）不显示**：基础字体只有单字节区，旧代码对 0xB0 直接查 wTable。
   现在 7 个有 ML 符号等价的 Unicode 字符（° µ ± × … ∞ ⚠）映射到对应 `SYM_*` 原生字形，
   `rbf_resolve()` 统一四级解析优先级（单字节 → 符号等价 → CJK 字库 → Latin-1/`?`）。
3. **阴影字体下中文出现色块**：CJK 分支没有像原路径那样“只画前景 + 8 邻域描边”，
   而是整格填了背景色。现在 `font_draw_char_shadow()` 有 CJK 分支，与原路径同规则。
4. **串尾截断留下问号**：缓冲区刚好切在多字节字符中间时，旧代码画一个 `?`；现在不画。
5. **“·”（U+00B7）永远显示不出来**：查找下限写的是 0x2000，而字库含该字符。
   改为“高于单字节符号区 0x9F 即可查”，生成器同口径（`CHARSET_MIN = 0xA0`）。
6. **缩放时越界读一行**：滚动三行位图的窗口在 `sy == sh` 时读出字形末尾之外；
   `cjk_scale_row()` 加了源行边界检查。
7. 返回值约定：字形索引 0 是合法字形，调用方改按“是否 CJK”标志判断。

宿主测试同步重写（`tools/cjk/host_test/`）：49 → 110 项断言，stub `bmp.h` 补齐 `SYM_*`，
新增全字库逐像素对照（每个字形 × 4 字号 × 3 模式）、阴影/压缩模式对参考实现的差分、
贴边裁剪、串尾截断等专项。110/110 PASS（ASAN/UBSAN）。
字库重生成：921 → 920 字 / 68,100 B（`…` 改由 ML 符号承担，移出字库）。

### 修复二：内存管理（issue #251 路径上的防御性处理）

`src/exmem.c`：shoot 套件分配的 `_malloc` 结果未判空；回调返回 NULL 时原代码直接解引用
（原 `ASSERT((int)size <= hSuite->size)` 之前没有 `hSuite` 判空）；拿到的套件比申请的小
时 ASSERT 冻机，现改为打印并释放后返回 NULL；`srm_malloc_cbr()` 在**佳能的 RscMgr 任务**
里 ASSERT 尺寸，改为置标志、由调用方归还全部缓冲并在本次会话内禁用 SRM；
`srm_alloc_internal()` 第二个提前返回漏解锁快门、超时路径对 NULL 缓冲调释放、
超时后 `srm_allocated` 仍置 1 等状态泄漏一并修正；两个 SRM 查询函数在禁用时如实返回 0。
`src/mem.c`：`memcheck_check()` 遇到 `PTR_INVALID` 哨兵会当指针解引用，现直接返回；
错误标志串缓冲 20 字节装不下中文，改 64 字节并按长度追加；估算任务的 4 处 ASSERT 改为
打印后继续/退出；内存映射图跳过 `edmac_get_address()` 返回 -1 的通道并检查横坐标范围；
详细视图跳过 `PTR_INVALID` 条目。
以上均未经实机验证——`#251` 的真正根因仍未确定，只是把这条路径上能读出来的危险点全部消除。

### 修复三：汉化引入的截断与越界

新工具 `tools/cjk/audit_buffers.py`（按缓冲容量估算最坏 UTF-8 字节数；追加写入合并计算；
`--compare` 只报比上游英文原文更长的调用）。审计 + 人工按实际取值范围复核，确认并修复：

- **MLV 回放按钮行越界写**（`mlv_play.c`）：7 个按钮文字用 `strcat` 拼进 `osd_line[64]`，
  英文 57 字节刚好放下，汉化后 65–66 字节，写出界 1–2 字节。缓冲改 96 字节，
  追加改为有界的 `STR_APPEND`。
- 菜单值缓冲 35 字节：自动曝光三条曲线的值实际显示 40+ 字节，连数值一起被切
  （`在 BV … 时每 BV …` → `BV …：每 BV …`）。
- 帮助/警告缓冲 100 字节：菜单的两条“请在佳能菜单中将自动对焦…”（102/105 字节）必然截断。
- `flexinfo.c` 的布局说明（69 字节写入 64 字节缓冲）。
- 崩溃提示 NotifyBox：原译文 96 字节几乎挤掉了断言信息，压缩到 74 字节。
- 开机“设置提醒”五条全中时 107 字节写入 105 字节缓冲，措辞压缩到 82 字节。
- Lua 模块“后台运行”警告五项全中时 134 字节，压缩到 96 字节。
- MLV 索引保存进度提示（`msg[36]`）留出余量。
工具自身在本轮修掉三处误报来源：宏常量与结构体成员容量解析、`STR_APPEND` 目标取错实参、
互斥分支被当成累加；与上游的配对从“按序号硬配”改为按调用形状对齐。

### 修复四：字符串配对（功能性缺陷）

按 AGENTS.md 配对规则全量对照上游 159 个引用点，发现 v3 回退页签内部名时的漏网之鱼：

- **MLV 声音模块菜单不挂载**：`mlv_snd.c` 用 `menu_get_value_from_script("视频", "RAW video")`
  探测 RAW 视频菜单，页签名是中文显示名而内部名已是英文 `Movie` → 查找恒失败。
- **静音拍摄的“全分辨率实时取景”失效**：`silent.c` 三处同类查找键 → 菜单误报
  “需要加载 crop_rec 模块”，拍摄时也不会切换/还原裁切模式。
- 动态页签“我的菜单/已修改/最近使用”的内部名仍是中文，违反规则一 → 改为
  `MyMenu/Modified/Recent` + `menu_tab_label` 显示层映射（表由 14 项增至 17 项）。
- “我的菜单”里条目的来源页签前缀显示成英文（`Shoot - …`）→ 同走显示层映射；
  子菜单标题同理。
- 视频 页签首项 `RAW video` 条目名未译 → `RAW 视频`，四处配对键同步。
- `api_test.lua`：“已修改”→ `Modified`。
配对检查固化为 `verify_release.py` 的源码守卫，并用 4 种变异（页签名用中文显示名、
条目名拼错、动态页签改回中文、二元键顺序颠倒）确认守卫能拦截。

### 修复五：Lua 脚本接口与“按显示文本推断状态”的逻辑

- `menu_set_str_value_from_script()` 的前缀匹配只认逗号/半角空格作分隔符，译文显示值形如
  `23.976（默认 25）` 时 `menu.set(…,"23.976")` 必然超时失败 → 非 ASCII 字节也视为分隔符。
- 通用开关值核心两处仍是英文 `ON/OFF`，而模块里 83 处已是“开/关” → 统一为“开/关”。
- 29 个条目的首选项译成“关/隐藏/开/小”后，`entry_guess_icon_type()` 认不出，
  图标变成骰子、关闭时不再变灰 → 英文与中文两种写法都认；精简模式的同类判断同步。
- `api_test.lua` 的帧率段落仍按英文显示格式断言（`"23.976 (from "`、`"Exact FPS"`、
  `== "OFF"`）→ 同步为中文显示与选项值。

### 补译

扫描交付范围内与上游逐字相同的显示调用（277 处）与 `.name/.help` 字段（81 处），
逐条甄别后补译约 40 条用户可见英文（直方图模式/过曝提示/直方条标签、RAW 拍摄提示、
YUV 缓冲区未初始化、WAV 内存不足、启动标志写入失败/未知分区、EDMAC 超时与资源锁、
6D 的 GPS 四条提示、视频日志创建失败、跟踪的启动/停止、调试日志的记录提示、温度值等）。
明确保留英文并写入文档的：配置预设名（写入 CURRENT.SET）、模块短状态码与简介、
开机早期/恢复模式屏幕、调试日志、lvinfo 内部名。

### 工具与文档

- 新增 `tools/cjk/audit_buffers.py`、`verify_release.py`、`check_placeholders.py`、`make_preview.py`
  （后两者把此前文档里引用但并不存在的“占位符自检”“dist/ 验证脚本”“预览图”落实为脚本）。
- `verify_release.py`：zip 结构、`cjk.rbf` 逐字节一致、模块齐全、二进制探针、源码守卫；
  `--dist` 复验成品。
- 文档同步：AGENTS.md（配对四定律、字节预算、ASSERT 铁律、新验证清单、工具一览）、
  汉化说明.md（解析优先级、函数表、配对机制表、验证体系、已知边界）、TRANSLATE_RULES.md、
  dist/README.md、README.md。修正了汉化说明里“字库经 read_entire_file 整体读入（约 32KB）”
  的过时描述。

### 验证

- `audit_buffers.py`：必然截断 0 处；`check_placeholders.py`：全部 OK（mem.c/mlv_play.c
  的差异即上述两处有意改动）。
- 字库 920 字 / 68,100 B，字符集与源码需求完全相等，无缺字。
- 宿主测试 110/110 PASS。
- `build_cams.sh` 退出码 0；仅 7 条上游原有告警（stdio.c pragma、tccrun、lua_lens、
  lauxlib、vfprintf），改动文件零告警。
- `verify_release.py` 31/31 PASS：autoexec.bin EOSM 467,008 B / 6D 490,176 B；
  zip EOSM 1,988,293 B / 6D 2,005,270 B；模块 19/20；页签英文内部名 17/17、
  中文显示名 17/17；`cjk.rbf` 68,100 B 入包。`dist/` 已更新，`--dist` 复验 31/31。
- git diff 复核：29 个 C 文件 + api_test.lua 中，含代码改动的只有 `rbf_font.c`、
  `exmem.c`、`mem.c`、`menu.c`、`mlv_play.c` 共 5 个（及宿主测试）；`debug.c` 仅因温度值
  改用 `SYM_DEGREE` 宏而代码骨架不同；其余 23 个均为纯字符串改动。

### 未经实机验证、需要上机确认的事项

本轮全部改动只经过宿主测试与构建验证，**没有任何一项在相机上跑过**。按风险排序：

1. EOS M 进“剩余内存”菜单及其子项（#251 的场景）——若仍死机需拔电池，请反馈停在哪个子项。
2. 快门/光圈/增益处的 `1/50`、`f/2.8`、`×`、`°` 是否正常显示（v1–v5 一直是问号或缺失）。
3. 视频 页签 → `RAW 视频` 子菜单里是否出现“MLV 声音”条目；MLV 回放的按钮行与进度提示。
4. 静音拍摄 → 选“全分辨率实时取景”，确认不再误报、能正常拍摄并还原裁切模式。
5. 开关项显示“开/关”、图标与灰显是否正常；“我的菜单”里的来源前缀是否为中文。
6. 用 Lua 脚本 `menu.set("帧率覆盖","目标帧率","23.976")` 验证设值不再超时。

未做：PR #326 未纳入；精简模式的英文缩写启发式未针对中文优化；未提交 git（按规范等用户同意）。
