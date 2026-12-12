# AGENTS.md — 墨灯 InkLantern · AI 代理操作规范

本仓库是**墨灯 InkLantern**——Magic Lantern 官方源
（`reticulatedpines/magiclantern_simplified`，dev 分支）的中文本地化项目，交付目标：**6D.116** 与 **EOSM.202** 两个机型的汉化固件。
任何 AI 代理在本仓库工作前必须通读本文档。

## 1. 目录导航

| 路径 | 归属 | 说明 |
|---|---|---|
| `src/ modules/ platform/ data/ …` | 上游 | 官方代码（含本项目的汉化改动与构建适配） |
| `src/rbf_font.c` | 本项目核心改动 | UTF-8 + CJK 渲染层，改动前先读 `汉化说明.md §2` |
| `data/fonts/cjk.rbf` | 本项目生成物 | 中文字库，由生成器产出，**不要手改** |
| `tools/cjk/` | 本项目工具 | 见下表 |
| `toolchain/` | 本地依赖（**不入 git**） | gcc-arm-none-eabi 4.8.4 + docutils，重建方法见 dist/README.md；rst2html 包装在 `tools/cjk/bin/` |
| `dist/` | 交付物 | 双机型 zip、预览图、交付 README |
| `logs/worklog.md` | 日志 | **唯一**的过程记录存放处；任何文档不得掺日志 |
| `汉化说明.md` | 文档 | 改造设计与规范（格式、术语、配对规则） |

| 工具 | 用途 |
|---|---|
| `gen_cjk_font.py` | 由源码字符串字面量派生字符集，生成 `cjk.rbf` |
| `host_test/run.sh` | 渲染层回归（真实 `rbf_font.c` + 假 VRAM + ASAN/UBSAN） |
| `check_placeholders.py` | 占位符自检：对照 git 提交比较格式串转换符 |
| `audit_buffers.py` | 截断审计：含中文的字符串写入定长缓冲是否超限 |
| `build_cams.sh` | 全量构建双机型 |
| `verify_release.py` | 交付门禁：zip 结构 + 二进制探针 + 字符串配对守卫 |
| `make_preview.py` | 按固件同款缩放规则生成字体预览图 |
| `TRANSLATE_RULES.md` | 翻译任务规则与术语表 |

## 2. 构建与测试命令

```bash
# 全量构建双机型（含清理；模块改动必须连带清理，上游已知缺陷）
bash tools/cjk/build_cams.sh

# 增量构建单机型
cd platform/EOSM.202 && ARM_BINPATH=$PWD/../../toolchain/gcc-arm-none-eabi-4_8-2014q3/bin \
  PATH=$PWD/../../tools/cjk/bin:$PATH make -j8

# 改了任何用户可见字符串之后，必须按顺序：
python3 tools/cjk/check_placeholders.py     # 0) 占位符自检（含代码改动的文件用 --allow 并人工复核差异）
python3 tools/cjk/audit_buffers.py          # 1) 截断审计（“必然截断”必须为 0）
python3 tools/cjk/gen_cjk_font.py           # 2) 重生成字库（字符集自动取自源码）
bash tools/cjk/host_test/run.sh             # 3) 渲染层回归（必须 110/110 PASS）
bash tools/cjk/build_cams.sh                # 4) 重出双机型 zip
python3 tools/cjk/verify_release.py         # 5) 交付门禁（全 PASS），再拷入 dist/ 并加 --dist 复验
```

工具链版本是 **gcc 4.8.4 2014q3**，与上游 CI 的新 GCC 假设不同——见 §5 禁区。

## 3. 硬性规则：字符串配对四定律

ML 大量用**字符串做跨文件耦合**。改任何字符串前先 `grep -rn` 全仓库查引用，四类配对
**必须两侧（或全部引用点）同步修改**，漏一处就静默丢菜单/丢功能（不报编译错误）。
第 1～3 类由 `verify_release.py` 的源码守卫自动检查，但仍应先查引用再动手。

1. **页签内部名必须保持英文**（Audio/Expo/…/Games）——实机验证：内部改成中文
   会导致 EOSM 开机红灯常亮、无法进入 ML 菜单（机制待查，与字体无关）。
   中文页签显示由 `src/menu.c` 的 `menu_tab_label()` 在**绘制时**映射实现
   （同 ryulin456 发布版的架构：内部英文键 + 显示层翻译）；新增页签时在此表补条目。
   - 动态页签同理：`MY_MENU_NAME`=`"MyMenu"`、`MOD_MENU_NAME`=`"Modified"`、
     `my_menu->name = "Recent"` 保持英文，中文名（我的菜单/已修改/最近使用）只在 `menu_tab_label` 表里。
   - 引用点形态：`menu_add / menu_remove / menu_find_by_name / is_menu_active /
     is_menu_selected / select_menu / select_menu_by_name / streq(menu->name,"…") /
     startswith(info->name,"…")`，**以及 `menu_*_from_script` 的页签名层**。
   - 教训：只回退 `menu_add` 的字面量不够——`mlv_snd.c`、`silent.c` 里以中文
     页签名作 `menu_get_value_from_script` 查找键的调用被漏掉，曾使 MLV 声音菜单
     不挂载、静音拍摄的“全分辨率实时取景”失效。
   - **菜单分组名/子菜单名不是页签**（如 `视频小功能`、`文件管理器`、`间隔拍摄`、
     `B门计时`、`RAW 视频`）：`menu_add(name,…)` 找不到同名菜单就新建一个无图标的
     隐藏菜单，所以它们**可以且应当翻译**，但同一名字的定义、`menu_add`、
     `MENU_PLACEHOLDER`、脚本查找键必须同译同改。页签内的菜单条目、帮助、提示全部中文，不受影响。
2. **MENU_PLACEHOLDER ↔ 模块 `.name`**：占位符按 `streq` 与真实条目配对替换
   （`menu.c` 的 `menu_update_placeholder`）。已汉化的配对例如：
   后期去闪烁 / 静音拍摄 / 自动向右曝光 / 双ISO / 照片风格 / 文件管理器 / 剪裁标记 /
   矢量示波器 / 剩余内存 / 间隔拍摄。
3. **脚本查找键**：`menu_get/set_value_from_script / menu_set_str_value_from_script /
   from_script / stress_test_toggle_menu_item` 的页签名、条目名、**选项值字符串**
   三层都要与真实菜单一致；`scripts/api_test.lua` 引用同一批名字和显示格式（含通用
   开关值“开/关”、帧率显示“23.976（默认 25）”），改 C 侧必同步 lua。
   - `menu.set(…,"值")` 的匹配规则：显示值以请求值开头、其后是逗号/空格/**任意非 ASCII
     字节**即命中，所以译文里值后面的全角标点不影响脚本。
   - Lua 的 `"ON"/"OFF"` 请求按布尔匹配，与显示文本无关，仍是接口约定值，不要翻译。
4. **核心按显示文本推断状态的逻辑**：翻译对应字面量时必须同步改这三处，否则图标与
   灰显状态悄悄退化——
   `entry_guess_icon_type()` 按**首选项**认开关（OFF/Hide/关/隐藏、ON/开、Small/小）；
   `junkie_get_shorttext()` 按值（ON/OFF/Default/Normal、开/关/默认/正常）决定是否只画名称；
   通用开关值由 `pickbox_string()` 与 `entry_default_display_info()` 输出（现为 开/关）。

## 4. 翻译规范（摘要，全文见 `汉化说明.md §3` 与 `tools/cjk/TRANSLATE_RULES.md`）

- 只译用户可见字符串：`.name/.help/.help2/CHOICES/MENU_SET_*/bmp_printf/NotifyBox` 等字面量。
- **禁区**（不译）：`DryosDebugMsg/console_printf/printf` 调试日志；文件名/路径/配置键
  （`CONFIG_INT("idle.dis.30min",…)` 的键名）；lvinfo 内部 `.name`（不渲染）；定长小缓冲
  字段（如 module.c 7 字节短状态码）；会写进配置文件的标识符（config.c 的预设名）；
  技术缩写 ISO/EV/RAW/MLV/Tv/Av/dB 等。
- 格式守恒：`%` 占位符数量与位置不变；`\n` 转义保留；内嵌引号用全角“”；中文标点全角。
- **字节预算**：中文每字 3 字节。定长缓冲的容量——菜单值 35、右信息 30、短值 15、
  帮助/警告 100、`bmp_printf` 128、`NotifyBox` 99、开机提醒 105——是按英文定的，
  译文放不下就被截断（半个字符或数值消失）。新文案要短到放得下，不要靠扩缓冲区；
  用 `strcat`/`STR_APPEND` 拼多个标签的缓冲区尤其要按 UTF-8 字节数复核。
- 修改后跑 `python3 tools/cjk/check_placeholders.py`（对照 git HEAD）与
  `python3 tools/cjk/audit_buffers.py`。

## 5. 构建系统禁区（gcc 4.8 兼容）

上游按新 GCC 编写，以下写法在 4.8 下会失败，**不要引入**；已有的豁免集中在
`Makefile.globals`（`-Wno-missing-field-initializers/-Wno-missing-braces/
-Wno-error=pragmas/-Wno-error=maybe-uninitialized`，且已移除 `-Wnull-dereference`）：

- GCC 6+ 专属警告选项 / pragma（`-Wnonnull-compare` 等）；
- `ar x --output`（binutils ≥2.31 选项）——用 `cd $(BUILD_DIR) && $(AR) x $(abspath $?) $(notdir …)`；
- case 标签后直接跟声明（C23 前非法，需空语句隔离）；
- 原型参数表内首次声明 struct（需文件级前置声明）。

## 5.5 内存池铁律（相机稳定性）

- **严禁长期持有 `fio_malloc`/`read_entire_file` 返回的内存**——它们来自
  MEM_TEMPORARY/DMA 池，佳能卡 I/O 与菜单操作依赖它（EOSM 最小最敏感）。
  需要常驻的数据：分块读入 `malloc`（cacheable 池）。参照
  `src/rbf_font.c` 的 `cjk_read_chunk`/`cjk_font_load` 与
  ryulin456 项目的 `read_entire_file_persistent`。
- EOSM 追加内存余量：`platform/EOSM.202/modules.hidden` 中的模块
  （arkanoid/bench/selftest/edmac）默认不驻留，卡上保留可手动加载。

## 5.6 ASSERT 铁律（相机稳定性）

- ML 的 `ASSERT` 失败 = 相机冻住直到拔电池。**可恢复**的路径不得用 ASSERT：
  佳能回调（RscMgr）、内存分配失败、拿到的套件比申请的小、菜单页切换——
  一律返回 NULL/0 并用 `printf` 留诊断。`src/exmem.c`（shoot 套件分配、
  SRM 尺寸校验）与 `src/mem.c`（内存估算任务）已按此处理。
- 遍历分配记录的代码要跳过 `PTR_INVALID`（0xFFFFFFFF）哨兵，不能当指针解引用。
- 缓冲区按 UTF-8 字节数复核（见 §4）；已修的 `mlv_play.c` 按钮行缓冲是前车之鉴。

## 6. 交付前验证清单

1. `bash tools/cjk/host_test/run.sh` → 110/110 PASS；
2. `python3 tools/cjk/audit_buffers.py` → “必然截断”为 0；
3. `bash tools/cjk/build_cams.sh` 退出码 0，改动文件零新增告警；
4. `python3 tools/cjk/verify_release.py` → 全 PASS（zip 结构、`cjk.rbf` 逐字节一致、
   页签/条目探针、本轮文案探针、旧文案无残留、字库无缺字、字符串配对守卫）；
   本轮涉及的新旧文案登记到脚本的 `RELEASE_PROBES` / `NEGATIVE_PROBES`；
5. 产物拷入 `dist/` 后 `python3 tools/cjk/verify_release.py --dist` 复验，
   `dist/字体渲染预览.png` 用 `make_preview.py` 重出；
6. git diff 复核：改动只落在字符串字面量与本文件所列适配点——§5 构建适配、
   §5.6 稳定性修复、`mlv_play.c` 按钮行缓冲（64→96 字节 + 有界追加）、
   `menu.c` 的 `menu.set` 分隔符匹配 / 图标推断 / 显示层映射。

## 7. 其他约束

- 不 push、不向上游提交；所有本地改动留在工作区（或征得用户同意后本地 commit）。
- `zebra-5dc.c`、`modules.included` 之外的模块（mlv_rec/bolt_rec/io_crypt/adtg_log/
  script 等）不属于本交付目标，非必要不动。
- 磁盘紧张时 `toolchain/gcc-arm.tar.bz2` 已删可不清；`toolchain/` 目录本身必须保留。
- 过程记录一律追加到 `logs/worklog.md`，文档（含本文件）不写日志。
