/*
 * test_main.c — ML CJK 渲染层宿主机像素级验收测试
 *
 * 方法论来自 retro-ws 项目的"像素级验收门"：改动中的渲染代码无法在
 * 本机跑相机固件，就在宿主机用假 VRAM + 金丝雀边界逐像素断言。
 *
 * 编译方式：run.sh 把 src/rbf_font.c 原样拷到本目录，本文件直接
 * #include 它 —— static 函数（utf8_next/cjk_font_load 等）可测，
 * 且保证测的就是真实源码，不是复制走样的版本。
 *
 * 测试分两类：
 *   - 期望值测试：宽度、步进、落点等按规格直接断言；
 *   - 差分测试：阴影/缩放绘制与一份**独立的参考实现**（ref_bit + 朴素
 *     邻域规则，不复用被测代码的滚动窗口）逐像素比对。
 * 全程开 ASAN/UBSAN：任何越界读写（含字库末尾字形）都会让测试崩溃。
 */
#include "rbf_font.c"    /* 引入被测代码 + stub dryos.h/bmp.h/beep.h */

#include <assert.h>
#include <unistd.h>       /* access()：宿主机专用 */

/* ---------------- 假 VRAM（带金丝雀护板） ---------------- */
#define VRAM_W 720
#define VRAM_H 480
#define GUARD  4096

static uint8_t vram_buf[GUARD + VRAM_W * VRAM_H + GUARD];
static uint8_t* vram_mid = vram_buf + GUARD;
static int      oob_hits = 0;      /* 越界写计数 */

static int canary_ok(void)
{
    for (int i = 0; i < GUARD; i++)
        if (vram_buf[i] != 0xA5 || vram_buf[GUARD + VRAM_W*VRAM_H + i] != 0xA5)
            return 0;
    return 1;
}

uint8_t* bmp_vram(void) { return vram_mid; }

void bmp_putpixel_fast(uint8_t * const bvram, int x, int y, uint8_t color)
{
    if (bvram != vram_mid) { oob_hits++; return; }
    if (x < 0 || x >= VRAM_W || y < 0 || y >= VRAM_H) { oob_hits++; return; }
    bvram[x + y * BMPPITCH] = color;
}

void bmp_putpixel(int x, int y, uint8_t color) { bmp_putpixel_fast(vram_mid, x, y, color); }

int bmp_printf(uint32_t fontspec, int x, int y, const char* fmt, ...)
{ (void)fontspec; (void)x; (void)y; (void)fmt; return 0; }

void bmp_fill(uint8_t color, int x, int y, int w, int h)
{
    for (int yy = y; yy < y + h; yy++)
        for (int xx = x; xx < x + w; xx++)
            bmp_putpixel_fast(vram_mid, xx, yy, color);
}

/* ---------------- 其余链接存根 ---------------- */
uint32_t ml_refresh_display_needed = 0;
uint8_t *BFNT_CHAR_CODES = NULL;
uint8_t *BFNT_BITMAP_OFFSET = NULL;
uint8_t *BFNT_BITMAP_DATA = NULL;

/* bfnt 存根：记录每个经基础字体路径绘制的字符码（ASCII 与单字节符号） */
static int bfnt_chars[256];
static int bfnt_calls = 0;
void bfnt_draw_char(int ch, int x, int y, int fg, int bg)
{
    (void)x;(void)y;(void)fg;(void)bg;
    if (bfnt_calls < (int)COUNT(bfnt_chars)) bfnt_chars[bfnt_calls] = ch;
    bfnt_calls++;
}
void bfnt_puts(const char *s, int x, int y, int fg, int bg) { (void)s;(void)x;(void)y;(void)fg;(void)bg; }
int  bfnt_char_get_width(int ch) { (void)ch; return 8; }

static void bfnt_reset(void) { bfnt_calls = 0; }
static int bfnt_seq_is(const int* expect, int n)
{
    if (bfnt_calls != n) return 0;
    for (int i = 0; i < n; i++)
        if (bfnt_chars[i] != expect[i]) return 0;
    return 1;
}

/* FIO 存根：走真实 stdio，端到端覆盖 cjk_font_load 的分块加载路径 */
ML_FILE FIO_OpenFile(const char* p, int f) { (void)f; return (ML_FILE)fopen(p, "rb"); }
int FIO_ReadFile(ML_FILE fd, void* b, int l) { return (int)fread(b, 1, l, (FILE*)fd); }
int FIO_CloseFile(ML_FILE fd) { return fclose((FILE*)fd) == 0 ? 0 : 1; }
int FIO_SeekSkipFile(ML_FILE fd, int o, int w) { return (int)fseek((FILE*)fd, o, w); }
int FIO_GetFileSize(const char* p, uint32_t* s)
{
    FILE* f = fopen(p, "rb");
    if (!f) return 1;
    fseek(f, 0, SEEK_END);
    *s = (uint32_t)ftell(f);
    fclose(f);
    return 0;
}
void* fio_malloc(int l) { return malloc(l); }
void fio_free(void* p) { free(p); }

void DryosDebugMsg(int a, int b, const char* fmt, ...) { (void)a;(void)b;(void)fmt; }

/* ---------------- 测试基建 ---------------- */
static int fails = 0, total = 0;
#define CHECK(cond, name) do { \
    total++; \
    if (cond) { printf("PASS  %s\n", name); } \
    else { fails++; printf("FAIL  %s   (%s:%d)\n", name, __FILE__, __LINE__); } \
} while (0)

static void clear_vram(void)
{
    memset(vram_mid, 0, VRAM_W * VRAM_H);
}

static int px(int x, int y) { return vram_mid[x + y * BMPPITCH]; }

static int count_val(uint8_t v, int x0, int y0, int x1, int y1)
{
    int n = 0;
    for (int y = y0; y < y1; y++)
        for (int x = x0; x < x1; x++)
            if (px(x, y) == v)
                n++;
    return n;
}
#define count_ink(x0,y0,x1,y1) count_val(9, x0, y0, x1, y1)   /* fg=9 */

/* 造一个假的基础字体（rbf_font.h 的 font，即 RBF 后端结构）：
 * 高度 12、ASCII 宽 8、cTable=NULL（ASCII/符号绘制走 bfnt 存根，宽度走 wTable） */
static font g_base;
static font* make_fake_base_font(void)
{
    memset(&g_base, 0, sizeof(g_base));
    g_base.hdr.height = 12;
    g_base.hdr.charFirst = 0x20;
    g_base.hdr.charLast = 0xFF;
    g_base.width = 8;
    for (int i = 0; i < 256; i++) g_base.wTable[i] = 8;
    font_dynamic[0].bitmap = (unsigned*) &g_base;   /* 与 bmp_puts 的类型双关一致 */
    return &g_base;
}

/* ---------------- 独立参考实现（差分测试的 oracle） ---------------- */

/* 最近邻缩放后的字形位图：不复用被测代码的 colmap/滚动窗口 */
static int ref_bit(int idx, int th, int dx, int dy)
{
    const int sh = cjk_font.hdr.height;
    const int wb = cjk_font.hdr.wbytes;
    const int sw = wb * 8;
    const uint8_t* g = cjk_font.glyphs + (uint32_t)idx * sh * wb;
    const int sx = dx * sw / th;
    const int sy = dy * sh / th;
    return (g[sy * wb + (sx >> 3)] >> (sx & 7)) & 1;
}

static int ref_any_neighbour(int idx, int th, int dx, int dy)
{
    for (int ey = -1; ey <= 1; ey++)
        for (int ex = -1; ex <= 1; ex++)
        {
            const int xx = dx + ex, yy = dy + ey;
            if (xx < 0 || xx >= th || yy < 0 || yy >= th) continue;
            if (ref_bit(idx, th, xx, yy)) return 1;
        }
    return 0;
}

/* 按“朴素规则”算出 (x+dx, y+dy) 处应有的像素值；返回 -1 表示应保持原样 */
static int ref_pixel(int idx, int th, int dx, int dy, int shadow, int bg, int fg)
{
    if (ref_bit(idx, th, dx, dy))
        return fg;
    if (shadow)
        return ref_any_neighbour(idx, th, dx, dy) ? bg : -1;
    return (bg == NO_BG_ERASE) ? -1 : bg;
}

/* 把一个字形按给定规格画在 (x,y)，与参考实现逐像素比对。
 * 返回不一致的像素数（0 = 完全一致） */
static int compare_glyph(int idx, int th, uint32_t spec, int x, int y, uint8_t untouched)
{
    clear_vram();
    if (untouched)
        memset(vram_mid, untouched, VRAM_W * VRAM_H);

    font* f = make_fake_base_font();
    g_base.hdr.height = th;                 /* 必须在 make_fake_base_font 之后设置 */
    bfnt_reset();

    const int bg = FONT_BG(spec);
    const int fg = FONT_FG(spec);
    int cp = -1;
    for (unsigned i = 0; i < cjk_font.hdr.count; i++)
        if (i == (unsigned)idx) cp = cjk_font.index[i];
    char buf[8];
    int n = 0;
    if (cp < 0x800)      { buf[n++] = 0xC0 | (cp >> 6);          buf[n++] = 0x80 | (cp & 0x3F); }
    else                 { buf[n++] = 0xE0 | (cp >> 12);         buf[n++] = 0x80 | ((cp >> 6) & 0x3F); buf[n++] = 0x80 | (cp & 0x3F); }
    buf[n] = 0;

    int adv = rbf_draw_string(f, x, y, buf, spec);
    if (adv != th) return 1000000 + adv;                     /* 步进必须等于目标高度 */
    if (bfnt_calls != 0) return 2000000;                     /* CJK 字形不得走基础字体路径 */

    int bad = 0;
    for (int dy = 0; dy < th; dy++)
    {
        const int yy = y + dy;
        for (int dx = 0; dx < th; dx++)
        {
            const int xx = x + dx;
            if (xx < 0 || xx >= VRAM_W || yy < 0 || yy >= VRAM_H) continue;
            const int want = ref_pixel(idx, th, dx, dy, (spec & SHADOW_MASK) ? 1 : 0, bg, fg);
            const int have = px(xx, yy);
            if (want < 0 ? have != untouched : have != want) bad++;
        }
    }
    g_base.hdr.height = 12;
    return bad;
}

/* ---------------- 用例 ---------------- */

static void test_utf8_next(void)
{
    const char* s;

    /* —— 常规 UTF-8 —— */
    s = "A";                CHECK(utf8_next(&s) == 0x41 && *s == 0, "utf8: ASCII");
    s = "\xE4\xB8\xAD";     CHECK(utf8_next(&s) == 0x4E2D && *s == 0, "utf8: 中 U+4E2D");
    s = "\xE2\x82\xAC";     CHECK(utf8_next(&s) == 0x20AC && *s == 0, "utf8: € U+20AC（3 字节）");
    s = "\xC2\xA9";         CHECK(utf8_next(&s) == 0xA9 && *s == 0, "utf8: © U+00A9（2 字节）");
    s = "\xF0\x9F\x98\x80"; CHECK(utf8_next(&s) == 0x1F600 && *s == 0, "utf8: 4 字节 emoji");

    /* —— ML 单字节符号必须原样直通（SYM_* 位于 0x7F..0x9F）—— */
    s = "\x80";             CHECK(utf8_next(&s) == 0x80 && *s == 0, "sym: SYM_ISO(0x80) 原样返回");
    s = "\x82\x38";         CHECK(utf8_next(&s) == 0x82 && utf8_next(&s) == '8', "sym: SYM_1_SLASH 后接数字不粘连");
    s = "\x80\x81\x82\x88\x8A\x8B";   /* ISO f/ 1/ × m ∞ */
    {
        int ok = 1;
        const int want[] = { 0x80, 0x81, 0x82, 0x88, 0x8A, 0x8B };
        for (int i = 0; i < 6; i++) ok = ok && (utf8_next(&s) == want[i]);
        CHECK(ok && *s == 0, "sym: 连续 6 个符号逐个直通");
    }
    s = "\xBF";             CHECK(utf8_next(&s) == 0xBF && *s == 0, "sym: 孤立续字节按单字节处理");
    s = "\xFF";             CHECK(utf8_next(&s) == 0xFF && *s == 0, "sym: 0xFF 按单字节处理");
    s = "\xE9";             CHECK(utf8_next(&s) == 0xE9 && *s == 0, "sym: 0xC2..0xF7 后面不是续字节 → 单字节");

    /* —— 截断与畸形 —— */
    s = "\xE4\xB8";         CHECK(utf8_next(&s) == 0 && *s == 0, "cut: 串尾截断的多字节序列 → 0（干净结束）");
    s = "\xE4\xB8" "x";     CHECK(utf8_next(&s) == '?' && utf8_next(&s) == 'x', "cut: 中间断开 → '?' 一次，后续照常");
    s = "\xE4";             CHECK(utf8_next(&s) == 0xE4, "cut: 只有首字节且到串尾 → 单字节");

    /* —— 连续解码 —— */
    s = "中a\x80文";
    CHECK(utf8_next(&s) == 0x4E2D, "utf8: 连续 1/4");
    CHECK(utf8_next(&s) == 'a',    "utf8: 连续 2/4");
    CHECK(utf8_next(&s) == 0x80,   "utf8: 连续 3/4（符号）");
    CHECK(utf8_next(&s) == 0x6587 && *s == 0, "utf8: 连续 4/4");
}

/* 依赖字库内容（如 · 是否在库中），必须在 cjk_font_load 之后调用 */
static void test_mapping(void)
{
    int cjk = 1;

    /* UTF-8 的特殊字符 → ML 符号字形 */
    cjk = 1; CHECK(rbf_resolve(0x00B0, &cjk) == 0x83 && !cjk, "map: °(U+00B0) → SYM_DEGREE");
    cjk = 1; CHECK(rbf_resolve(0x00B1, &cjk) == 0x85 && !cjk, "map: ±(U+00B1) → SYM_PLUSMINUS");
    cjk = 1; CHECK(rbf_resolve(0x00D7, &cjk) == 0x88 && !cjk, "map: ×(U+00D7) → SYM_TIMES");
    cjk = 1; CHECK(rbf_resolve(0x00B5, &cjk) == 0x84 && !cjk, "map: µ(U+00B5) → SYM_MICRO");
    cjk = 1; CHECK(rbf_resolve(0x221E, &cjk) == 0x8B && !cjk, "map: ∞(U+221E) → SYM_INFTY");
    cjk = 1; CHECK(rbf_resolve(0x2026, &cjk) == 0x7F && !cjk, "map: …(U+2026) → SYM_DOTS");

    /* 单字节符号与 ASCII 原样走基础字体 */
    cjk = 1; CHECK(rbf_resolve(0x00, &cjk) == 0,     "map: 0 → 不绘制");
    cjk = 1; CHECK(rbf_resolve('A', &cjk) == 'A' && !cjk,    "map: ASCII 原样");
    cjk = 1; CHECK(rbf_resolve(0x80, &cjk) == 0x80 && !cjk,  "map: SYM_ISO 原样");
    cjk = 1; CHECK(rbf_resolve(0x9F, &cjk) == 0x9F && !cjk,  "map: SYM_ETTR 原样");

    /* 无字形的码点 → '?' */
    cjk = 1; CHECK(rbf_resolve(0x0100, &cjk) == '?' && !cjk, "map: 拉丁扩展区无字形 → '?'");
    cjk = 1; CHECK(rbf_resolve(0x1F600, &cjk) == '?' && !cjk, "map: emoji 无字形 → '?'");
    cjk = 1; CHECK(rbf_resolve(0x3042, &cjk) == '?' && !cjk, "map: 平假名不在测试字库 → '?'");

    /* 码点 ≤ 0xFF 但存在于 CJK 字库：必须按 CJK 字形处理（不是基础字体字符码） */
    cjk = 0;
    {
        const int v = rbf_resolve(0x00B7, &cjk);     /* 间隔号 · */
        CHECK(cjk && v >= 0 && cjk_font.index[v] == 0x00B7, "map: ·(U+00B7) 在字库中 → CJK 字形索引");
    }
    CHECK(cjk_glyph_lookup(0x00B0) < 0, "map: ° 不进 CJK 字库（由符号映射负责）");
    CHECK(cjk_glyph_lookup(0x2026) < 0, "map: … 不进 CJK 字库（由符号映射负责）");
}

static void test_cjk_load_and_lookup(void)
{
    cjk_font_load();
    CHECK(cjk_font.index != NULL, "cjk: cjk.rbf 分块加载成功");
    CHECK(cjk_font.hdr.height == 24, "cjk: 原生 height=24");
    CHECK(cjk_font.hdr.wbytes == 3, "cjk: wbytes=3");
    CHECK(cjk_font.hdr.count >= 20, "cjk: count>=20（测试字集+标点集）");
    CHECK(cjk_glyph_lookup(0x4E2D) >= 0, "cjk: lookup 中 命中");
    CHECK(cjk_glyph_lookup(0x3000) == -1, "cjk: 不存在的码点 miss");
    CHECK(cjk_glyph_lookup('A') == -1, "cjk: ASCII 不进 CJK 表");
    CHECK(cjk_glyph_lookup(0x10000) == -1, "cjk: >0xFFFF 拒绝");

    /* 索引必须升序，二分查找才成立 */
    int sorted = 1;
    for (unsigned i = 1; i < cjk_font.hdr.count; i++)
        if (cjk_font.index[i - 1] >= cjk_font.index[i]) sorted = 0;
    CHECK(sorted, "cjk: 码点索引严格升序");
}

static void test_widths(void)
{
    font* f = make_fake_base_font();
    int r;

    CHECK(rbf_str_width(f, "A") == 8, "width: 单个 ASCII = 8");
    CHECK(rbf_str_width(f, "中") == 12, "width: 单个中文 = 基础字体高 12");
    CHECK(rbf_str_width(f, "中A中") == 12 + 8 + 12, "width: 中A中 = 32");
    CHECK(rbf_str_width(f, "中\nAAAA中") == MAX(12, 4 * 8 + 12), "width: 多行取最长行");

    /* 符号宽度取自基础字体的宽度表 */
    g_base.wTable[0x80] = 13;
    CHECK(rbf_str_width(f, "\x80") == 13, "width: SYM_ISO 宽度 = wTable[0x80]");
    CHECK(rbf_str_width(f, "\x80中") == 13 + 12, "width: 符号+中文混排");
    g_base.wTable[0x80] = 8;

    /* UTF-8 ° 用符号宽度 */
    CHECK(rbf_str_width(f, "\xC2\xB0") == g_base.wTable[0x83], "width: UTF-8 ° = SYM_DEGREE 宽度");

    /* 串尾截断的多字节序列宽度为 0 */
    CHECK(rbf_str_width(f, "中\xE4\xB8") == 12, "width: 串尾截断序列不计宽");

    r = rbf_str_clipped_width(f, "中中中", 24);
    CHECK(r == 24, "width: 裁剪到 24px -> 2 个中文");
    r = rbf_strlen_clipped(f, "中中中", 24);
    CHECK(r == 6, "strlen_clipped: 24px -> 6 字节");
    r = rbf_str_clipped_width(f, "中中A中", 36);
    CHECK(r == 32, "width: 裁剪边界 (12+12+8=32 恰好放下)");
}

static void test_symbol_draw(void)
{
    font* f = make_fake_base_font();
    uint32_t spec = FONT(0 << 16, 9, 2);

    /* ISO 符号 + 数字：全部经基础字体路径，字符码原样 */
    clear_vram(); bfnt_reset();
    {
        char b[] = "\x80" "100";
        const int want[] = { 0x80, '1', '0', '0' };
        int l = rbf_draw_string(f, 0, 4, b, spec);
        CHECK(bfnt_seq_is(want, 4) && l == 32, "draw: SYM_ISO+\"100\" 原样绘制，步进 4×8");
    }

    /* UTF-8 的 ° 映射到 SYM_DEGREE 字形 */
    clear_vram(); bfnt_reset();
    {
        char b[] = "180\xC2\xB0";
        const int want[] = { '1', '8', '0', 0x83 };
        rbf_draw_string(f, 0, 4, b, spec);
        CHECK(bfnt_seq_is(want, 4), "draw: \"180°\" 的 ° 用 SYM_DEGREE 字形");
    }

    /* UTF-8 × 映射到 SYM_TIMES */
    clear_vram(); bfnt_reset();
    {
        char b[] = "16\xC3\x97" "31";
        const int want[] = { '1', '6', 0x88, '3', '1' };
        rbf_draw_string(f, 0, 4, b, spec);
        CHECK(bfnt_seq_is(want, 5), "draw: \"16×31\" 的 × 用 SYM_TIMES 字形");
    }

    /* 快门速度写法：SYM_1_SLASH + 数字，后面紧跟中文也不粘连 */
    clear_vram(); bfnt_reset();
    {
        char b[] = "\x82" "125" "秒";
        const int want[] = { 0x82, '1', '2', '5' };
        int l = rbf_draw_string(f, 0, 4, b, spec);
        CHECK(bfnt_seq_is(want, 4) && l == 32 + 12, "draw: 1/125秒 —— 符号、数字、中文各走各路");
        CHECK(count_ink(32, 4, 44, 16) > 10, "draw: 1/125秒 —— 中文落在符号与数字之后");
    }
}

static void test_clean_truncation(void)
{
    font* f = make_fake_base_font();
    uint32_t spec = FONT(0 << 16, 9, 2);

    /* 串尾被截断的多字节序列：不画 '?'，不推进 */
    clear_vram(); bfnt_reset();
    {
        char b[] = "中\xE4\xB8";
        int l = rbf_draw_string(f, 10, 10, b, spec);
        CHECK(l == 12, "trunc: 截断的半个字不占步进");
        CHECK(bfnt_calls == 0, "trunc: 截断的半个字不画 '?'");
        CHECK(count_ink(22, 0, 720, 480) == 0, "trunc: 截断的半个字不产生墨迹");
    }

    /* 未知码点才画 '?' */
    clear_vram(); bfnt_reset();
    {
        char b[] = "\xE2\x80\x8B";                    /* U+200B：测试字库里没有 */
        int l = rbf_draw_string(f, 0, 4, b, spec);
        CHECK(l == 8 && bfnt_seq_is((int[]){ '?' }, 1), "trunc: 无字形码点回退 '?'，步进 8");
    }
}

static void test_draw_pixels(void)
{
    font* f = make_fake_base_font();
    uint32_t spec = FONT(0 << 16, 9 /*fg*/, 2 /*bg*/);

    /* rbf_draw_string 会临时写输入串（按行切断），必须传可写缓冲 */
    clear_vram();
    {
        char b1[] = "中";
        int l = rbf_draw_string(f, 10, 10, b1, spec);
        CHECK(l == 12, "draw: 返回 advance = 12（基础字体高）");
        CHECK(count_ink(10, 10, 22, 22) > 10, "draw: 中文有墨迹（12px 格）");
        CHECK(count_val(2, 10, 10, 22, 22) > 0, "draw: 非阴影路径用背景色填充字格");
        CHECK(count_val(0, 10, 10, 22, 22) == 0, "draw: 非阴影路径字格内不留透明像素");
        CHECK(count_ink(22, 0, 720, 480) == 0, "draw: 墨迹不出 12px 宽格");
        CHECK(count_ink(0, 22, 720, 480) == 0, "draw: 墨迹不出 12px 高格");
    }

    /* 混合 ASCII：ASCII 走 bfnt（无墨迹），但 advance 正确推进 */
    clear_vram(); bfnt_reset();
    {
        char b2[] = "A中B";
        rbf_draw_string(f, 0, 4, b2, spec);
        CHECK(count_ink(8, 4, 20, 16) > 10, "draw: 混排时中文落在第二个格");
        CHECK(count_ink(0, 4, 8, 16) == 0 && count_ink(20, 4, 36, 16) == 0,
              "draw: ASCII 槽位无墨迹（bfnt 存根）");
        CHECK(bfnt_seq_is((int[]){ 'A', 'B' }, 2), "draw: 混排时 ASCII 经基础字体路径");
    }

    /* 多行：第二行 y 偏移 = 基础字体高度 12 */
    clear_vram();
    {
        char b4[] = "中\n中";
        rbf_draw_string(f, 0, 4, b4, spec);
        CHECK(count_ink(0, 4, 16, 16) > 10, "draw: 第 1 行");
        CHECK(count_ink(0, 16, 16, 28) > 10, "draw: 第 2 行 y+=12");
    }

    CHECK(canary_ok() && oob_hits == 0, "draw: 金丝雀完整、无越界写");
}

static void test_clipped_and_justified(void)
{
    clear_vram();
    font* f = make_fake_base_font();
    /* 注意 FONT_TEXT_WIDTH 是 6bit 量化编码：40 会解码成 48（恰好 3 个中文）。
       用 32（解码仍为 32）才能验证第 3 个字被裁掉。 */
    uint32_t spec = FONT(0 << 16, 9, 2) | FONT_ALIGN_LEFT | FONT_TEXT_WIDTH(32) | FONT_ALIGN_FILL;

    {
        char b5[] = "中中中中";
        rbf_draw_string(f, 0, 4, b5, spec);
        CHECK(count_ink(0, 4, 12, 16) > 10, "clip: 第 1 个中文绘出");
        CHECK(count_ink(32, 4, 720, 480) == 0, "clip: 32px 外无墨迹");
    }

    /* JUSTIFIED 分支（Bresenham 拉伸路径，含 CJK 解码循环） */
    clear_vram();
    spec = FONT(0 << 16, 9, 2) | FONT_ALIGN_JUSTIFIED | FONT_TEXT_WIDTH(200) | FONT_ALIGN_FILL;
    {
        char b6[] = "中文测试菜单项";
        rbf_draw_string(f, 0, 4, b6, spec);
        CHECK(count_ink(0, 4, 210, 24) > 50, "justified: CJK 拉伸绘制有墨迹");
        CHECK(canary_ok() && oob_hits == 0, "justified: 无越界");
    }

    /* CENTER 对齐 */
    clear_vram();
    spec = FONT(0 << 16, 9, 2) | FONT_ALIGN_CENTER | FONT_TEXT_WIDTH(320);
    {
        char b7[] = "中";
        rbf_draw_string(f, 160, 4, b7, spec);
        /* 窗口 320、锚点 160：窗口左缘 160-320 = 0，左留白 (320-12)/2 = 154 */
        CHECK(count_ink(154, 4, 166, 16) > 10, "center: 居中绘制");
        CHECK(count_ink(0, 4, 154, 16) == 0 && count_ink(166, 4, 720, 16) == 0, "center: 两侧留白");
    }

    /* RIGHT 对齐：末尾紧贴锚点 */
    clear_vram();
    spec = FONT(0 << 16, 9, 2) | FONT_ALIGN_RIGHT | FONT_TEXT_WIDTH(200);
    {
        char b8[] = "文";
        rbf_draw_string(f, 200, 4, b8, spec);
        CHECK(count_ink(188, 4, 200, 16) > 10 && count_ink(200, 4, 720, 16) == 0, "right: 右对齐绘制");
    }
}

static void test_scaling(void)
{
    font* f = make_fake_base_font();      /* h=12 */
    uint32_t spec = FONT(0 << 16, 9, 2);
    char b[] = "中";

    clear_vram();
    int adv = rbf_draw_string(f, 100, 100, b, spec);
    CHECK(adv == 12 && count_ink(100, 100, 112, 112) > 10, "scale: 12px（下采样）");

    g_base.hdr.height = 32;               /* 换 32px 基础字体 */
    clear_vram();
    adv = rbf_draw_string(&g_base, 100, 200, b, spec);
    CHECK(adv == 32 && count_ink(100, 200, 132, 232) > 60, "scale: 32px（上采样）");
    CHECK(count_ink(132, 200, 720, 480) == 0, "scale: 32px 不越 32 格");

    /* 超过上限的高度：绘制与宽度一并钳到 64，二者保持一致 */
    g_base.hdr.height = 100;
    CHECK(rbf_str_width(&g_base, "中") == cjk_char_width(&g_base), "scale: 高度>64 时宽度与钳位一致");
    clear_vram();
    adv = rbf_draw_string(&g_base, 100, 100, b, spec);
    CHECK(adv == 64 && count_ink(164, 0, 720, 480) == 0, "scale: 高度>64 时绘制钳到 64");

    /* 高度为 0：不绘制、不推进、不除零 */
    g_base.hdr.height = 0;
    clear_vram();
    adv = rbf_draw_string(&g_base, 100, 100, b, spec);
    CHECK(adv == 0 && count_ink(0, 0, 720, 480) == 0, "scale: 高度 0 安全返回");

    g_base.hdr.height = 12;               /* 还原 */
    CHECK(canary_ok() && oob_hits == 0, "scale: 金丝雀完整");
}

/* 字库里码点最小的字形索引为 0：它必须能正常绘制，不能被当成“空” */
static void test_glyph_index_zero(void)
{
    const int cp0 = cjk_font.index[0];
    font* f = make_fake_base_font();
    char b[4];
    int n = 0;
    if (cp0 < 0x800) { b[n++] = (char)(0xC0 | (cp0 >> 6)); b[n++] = (char)(0x80 | (cp0 & 0x3F)); }
    else             { b[n++] = (char)(0xE0 | (cp0 >> 12)); b[n++] = (char)(0x80 | ((cp0 >> 6) & 0x3F)); b[n++] = (char)(0x80 | (cp0 & 0x3F)); }
    b[n] = 0;

    clear_vram(); bfnt_reset();
    int adv = rbf_draw_string(f, 50, 50, b, FONT(0 << 16, 9, 3));
    const int ink = count_ink(50, 50, 62, 62);
    CHECK(adv == 12, "idx0: 索引 0 的字形步进正常（=12）");
    CHECK(bfnt_calls == 0 && ink > 0, "idx0: 索引 0 的字形从 CJK 字库绘制");
    CHECK(rbf_str_width(f, b) == 12, "idx0: 索引 0 的字形测宽正常");
}

/* 阴影 / 背景填充 / 透明：与独立参考实现逐像素比对 */
static void test_shadow_and_background(void)
{
    const int sizes[] = { 1, 7, 12, 23, 28, 32, 40, 64 };
    const uint32_t plain     = FONT(0 << 16, 9, 3);                  /* fg=9 bg=3 */
    const uint32_t erase     = FONT(0 << 16, 9, NO_BG_ERASE);
    const uint32_t shadow    = SHADOW_FONT(FONT(0 << 16, 9, 3));     /* 描边色=3 */
    const uint32_t shadow45  = SHADOW_FONT(FONT(0 << 16, 1, 45));

    int idx_zhong = cjk_glyph_lookup(0x4E2D);     /* 中 */
    int idx_yong  = cjk_glyph_lookup(0x6C38);     /* 永：笔画密，描边覆盖面大 */
    CHECK(idx_zhong >= 0 && idx_yong >= 0, "shadow: 测试字形在字库中");

    int bad_plain = 0, bad_erase = 0, bad_shadow = 0, bad_shadow45 = 0;
    const int glyphs[] = { idx_zhong, idx_yong };
    for (unsigned gi = 0; gi < COUNT(glyphs); gi++)
    {
        for (unsigned si = 0; si < COUNT(sizes); si++)
        {
            const int th = sizes[si];
            bad_plain    += compare_glyph(glyphs[gi], th, plain,    300, 100, 0);
            bad_erase    += compare_glyph(glyphs[gi], th, erase,    300, 100, 77);
            bad_shadow   += compare_glyph(glyphs[gi], th, shadow,   300, 100, 0);
            bad_shadow45 += compare_glyph(glyphs[gi], th, shadow45, 300, 100, 0);
        }
    }
    CHECK(bad_plain == 0,    "shadow: 非阴影+背景填充 == 参考实现（8 种字号 × 2 字形）");
    CHECK(bad_erase == 0,    "shadow: NO_BG_ERASE 不动底图 == 参考实现");
    CHECK(bad_shadow == 0,   "shadow: 阴影描边 == 参考实现（fg + 8 邻域描边）");
    CHECK(bad_shadow45 == 0, "shadow: 阴影描边（其他配色）== 参考实现");

    /* 阴影路径必须是透明的：字格内留有 untouched 像素，且描边像素紧邻笔画 */
    clear_vram();
    {
        font* f = make_fake_base_font();
        g_base.hdr.height = 23;
        char b[] = "永";
        rbf_draw_string(f, 300, 100, b, shadow);
        g_base.hdr.height = 12;
        const int n_trans = count_val(0, 300, 100, 323, 123);
        const int n_edge  = count_val(3, 300, 100, 323, 123);
        CHECK(n_trans > 0, "shadow: 阴影路径字格内保持透明像素");
        CHECK(n_edge > 0,  "shadow: 阴影路径有描边像素");

        /* 每个描边像素必须 8 邻接某个笔画像素 */
        int ok = 1;
        for (int y = 0; y < 23 && ok; y++)
            for (int x = 0; x < 23 && ok; x++)
            {
                if (px(300 + x, 100 + y) != 3) continue;
                int near = 0;
                for (int ey = -1; ey <= 1 && !near; ey++)
                    for (int ex = -1; ex <= 1 && !near; ex++)
                        if (px(300 + x + ex, 100 + y + ey) == 9) near = 1;
                ok = near;
            }
        CHECK(ok, "shadow: 每个描边像素都紧邻笔画");
    }

    /* 压缩（两端对齐挤压）：非阴影跳过首列；阴影路径不受影响 */
    {
        const uint32_t cond_plain  = plain    | FONT_CONDENSED;
        const uint32_t cond_shadow = shadow   | FONT_CONDENSED;
        clear_vram();
        font* f = make_fake_base_font();
        g_base.hdr.height = 23;
        char b[] = "中";
        rbf_draw_string(f, 300, 100, b, cond_plain);
        rbf_draw_string(f, 300, 200, b, cond_shadow);
        g_base.hdr.height = 12;

        const int first_col_ink = count_ink(300, 100, 301, 123);
        const int first_col_bg  = count_val(3, 300, 100, 301, 123);
        int bad = 0;
        for (int y = 0; y < 23; y++)
            for (int x = 1; x < 23; x++)
            {
                const int want = ref_pixel(idx_zhong, 23, x, y, 0, 3, 9);
                if (want >= 0 && px(300 + x, 100 + y) != want) bad++;
            }
        CHECK(first_col_ink == 0 && first_col_bg == 23 && bad == 0,
              "shadow: 压缩模式跳过首列字形、首列填背景，其余 == 参考");

        int bad_s = 0;
        for (int y = 0; y < 23; y++)
            for (int x = 0; x < 23; x++)
            {
                const int want = ref_pixel(idx_zhong, 23, x, y, 1, 3, 9);
                if (want >= 0 && px(300 + x, 200 + y) != want) bad_s++;
            }
        CHECK(bad_s == 0, "shadow: 压缩标志不影响阴影路径");
    }

    CHECK(canary_ok() && oob_hits == 0, "shadow: 无越界写");
}

/* 全字库扫描：每个字形 × 多种字号 × 三种绘制方式，交给 ASAN 抓任何越界
 * （尤其是字库最后一个字形——滚动窗口在底边会多取一行） */
static void test_full_font_sweep(void)
{
    const int sizes[] = { 12, 23, 40, 64 };
    const uint32_t specs[] =
    {
        FONT(0 << 16, 9, 3),
        FONT(0 << 16, 9, NO_BG_ERASE),
        SHADOW_FONT(FONT(0 << 16, 9, 3)),
    };
    unsigned glyphs = 0, draws = 0, bad = 0;
    for (unsigned i = 0; i < cjk_font.hdr.count; i++)
    {
        glyphs++;
        for (unsigned si = 0; si < COUNT(sizes); si++)
            for (unsigned spi = 0; spi < COUNT(specs); spi++)
            {
                draws++;
                int r = compare_glyph((int)i, sizes[si], specs[spi], 200, 100, 0);
                if (r)
                {
                    bad++;
                    if (bad <= 12)
                        printf("      不一致: U+%04X 字号 %d 方式 %u → 返回 %d\n",
                               cjk_font.index[i], sizes[si], (unsigned)spi, r);
                }
            }
    }
    printf("      （扫描 %u 个字形 × %zu 字号 × %zu 方式 = %u 次绘制）\n",
           glyphs, COUNT(sizes), COUNT(specs), draws);
    CHECK(glyphs > 0 && bad == 0, "sweep: 全字库逐像素 == 参考实现，无越界读写");
    CHECK(canary_ok() && oob_hits == 0, "sweep: 金丝雀完整");
}

/* 贴边：字格超出 VRAM 图层边界的部分必须被裁掉，而不是绕到别处 */
static void test_edge_clipping(void)
{
    const uint32_t plain  = FONT(0 << 16, 9, 3);
    const uint32_t shadow = SHADOW_FONT(FONT(0 << 16, 9, 3));
    const int idx = cjk_glyph_lookup(0x4E2D);
    int bad = 0, transparent_corner_ok = 1;

    for (unsigned si = 0; si < 2; si++)
    {
        const uint32_t spec = si ? shadow : plain;
        const int th = 23;
        const int X = VRAM_W - 10;                 /* 字格伸出右边界 13 像素 */

        clear_vram();
        font* f = make_fake_base_font();
        g_base.hdr.height = th;
        char b[] = "中";
        int adv = rbf_draw_string(f, X, 100, b, spec);
        g_base.hdr.height = 12;
        if (adv != th) bad++;

        /* 可见部分 == 参考；图层外不得有任何写入（下一行行首必须干净） */
        for (int dy = 0; dy < th; dy++)
            for (int dx = 0; dx < th; dx++)
            {
                const int xx = X + dx;
                if (xx >= VRAM_W) continue;
                const int want = ref_pixel(idx, th, dx, dy, si, 3, 9);
                if (want >= 0 && px(xx, 100 + dy) != want) bad++;
            }
        if (count_val(3, 0, 100, VRAM_W, 124) != count_val(3, X, 100, VRAM_W, 123)) bad++;
        if (count_val(3, 0, 0, VRAM_W, 100) != 0) bad++;
    }
    CHECK(bad == 0, "edge: 右侧贴边 —— 可见部分 == 参考，图层外零写入");

    /* 底边贴边：超出的行被跳过 */
    {
        const int th = 40;
        clear_vram();
        font* f = make_fake_base_font();
        g_base.hdr.height = th;
        char b[] = "中";
        rbf_draw_string(f, 300, VRAM_H - 10, b, plain);
        g_base.hdr.height = 12;
        int bad2 = 0;
        for (int dy = 0; dy < th; dy++)
            for (int dx = 0; dx < th; dx++)
            {
                const int yy = VRAM_H - 10 + dy;
                if (yy >= VRAM_H) continue;
                const int want = ref_pixel(idx, th, dx, dy, 0, 3, 9);
                if (want >= 0 && px(300 + dx, yy) != want) bad2++;
            }
        CHECK(bad2 == 0, "edge: 底边贴边 —— 可见行 == 参考");
    }

    /* 整个字格都在图层外：什么都不画 */
    {
        clear_vram();
        font* f = make_fake_base_font();
        char b[] = "中";
        int adv = rbf_draw_string(f, VRAM_W + 5, 100, b, plain);
        CHECK(adv == 12 && count_val(3, 0, 0, VRAM_W, VRAM_H) == 0, "edge: 完全在图层外不写入，步进照常");
    }

    /* y=0 首行被库存边界规则跳过（y+dy <= BMP_H_MINUS），这是既有行为 */
    {
        clear_vram();
        font* f = make_fake_base_font();
        char b[] = "中";
        rbf_draw_string(f, 300, 0, b, plain);
        transparent_corner_ok = (px(300, 0) == 0);
        CHECK(transparent_corner_ok, "edge: y=0 行沿用了库存的跳行规则（记录既有行为）");
    }

    CHECK(canary_ok() && oob_hits == 0, "edge: 金丝雀完整、无越界写");
}

int main(void)
{
    memset(vram_buf, 0xA5, sizeof(vram_buf));

    test_utf8_next();

    /* run.sh 会用测试字符集生成字库；cjk_font_load 读固定路径 ML/FONTS/CJK.RBF */
    const char* rbf = getenv("CJK_TEST_RBF");
    if (!rbf) rbf = "cjk_test.rbf";
    if (access(rbf, R_OK) != 0) { fprintf(stderr, "找不到测试字体 %s\n", rbf); return 2; }
    if (system("mkdir -p ML/FONTS") != 0) { fprintf(stderr, "建目录失败\n"); return 2; }
    char cmd[512];
    snprintf(cmd, sizeof(cmd), "cp '%s' ML/FONTS/CJK.RBF", rbf);
    if (system(cmd) != 0) { fprintf(stderr, "复制测试字体失败\n"); return 2; }

    test_cjk_load_and_lookup();
    test_mapping();
    test_widths();
    test_symbol_draw();
    test_clean_truncation();
    test_glyph_index_zero();
    test_draw_pixels();
    test_clipped_and_justified();
    test_scaling();
    test_shadow_and_background();
    test_full_font_sweep();
    test_edge_clipping();

    printf("\n==== %d/%d PASS, %d FAIL ====\n", total - fails, total, fails);
    return fails ? 1 : 0;
}
