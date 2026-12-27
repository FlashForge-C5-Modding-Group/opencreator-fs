/*
 * The boot screen: logo, what the printer is doing and a moving bar, drawn
 * straight to the framebuffer. firmware/bootlogo.sh writes what to show to its
 * standard input, one line at a time:
 *
 *     FROM TO TEXT
 *
 * The bar runs to FROM percent and then creeps towards TO while the step lasts.
 * SIGUSR1: the touchscreen's program is about to start. It shows that until the
 * other program draws, which it sees in the screen's memory, and never draws
 * over it. The end of the input ends it too; the picture stays.
 *
 *     bootscreen [FILE]    FILE: a 480x800 picture in a file, for a test
 *
 * Drawn 800 wide and 480 high; the panel is mounted on its side.
 */
#include <errno.h>
#include <fcntl.h>
#include <linux/fb.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#include "assets.h"

#define WIDTH 800
#define HEIGHT 480
#define BAR_X 220
#define BAR_Y 440
#define BAR_W 360
#define BAR_H 8
#define TEXT_Y 398
#define FRAME_MS 33
#define FADE_MS 180
#define LAST_MS 60000 /* a touchscreen's program that takes longer has failed */

typedef struct { uint8_t r, g, b; } colour;

static const colour BACKGROUND = {0x15, 0x1a, 0x22}, LIGHT = {0xf5, 0xf2, 0xec},
                    MUTED = {0x9a, 0xa3, 0xb0}, TRACK = {0x2c, 0x33, 0x3e}, FILL = {0xb9, 0xb8, 0xb5};
static const char LAST[] = "Starting the touchscreen";

static uint8_t *screen;
/* The same memory past the processor's cache: the 2D engine that HappyScreen
 * draws with does not go through it. NULL when there is no such view. */
static volatile const uint8_t *seen;
static uint32_t drawn[BAR_W];
static int watching;
static struct fb_var_screeninfo var;
static uint32_t stride;
static volatile sig_atomic_t finish;

static void on_finish(int signal) { (void)signal; finish = 1; }

static double now_ms(void) {
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}

static colour mix(colour under, colour over, int alpha) {
	colour c = {under.r + (over.r - under.r) * alpha / 255, under.g + (over.g - under.g) * alpha / 255,
	            under.b + (over.b - under.b) * alpha / 255};
	return c;
}

static size_t place(uint32_t x, uint32_t y) {
	uint32_t px = x, py = y;
	if (var.xres < WIDTH) {
		px = y;
		py = WIDTH - 1 - x;
	}
	return (py + var.yoffset) * stride + (px + var.xoffset) * (var.bits_per_pixel / 8);
}

static uint32_t pixel_at(volatile const uint8_t *from) {
	return var.bits_per_pixel == 32 ? *(volatile const uint32_t *)from : *(volatile const uint16_t *)from;
}

static uint32_t encode(colour c) {
	uint32_t pixel = (uint32_t)(c.r >> (8 - var.red.length)) << var.red.offset |
	                 (uint32_t)(c.g >> (8 - var.green.length)) << var.green.offset |
	                 (uint32_t)(c.b >> (8 - var.blue.length)) << var.blue.offset;
	if (var.transp.length) {
		pixel |= ((1u << var.transp.length) - 1) << var.transp.offset;
	}
	return pixel;
}

static void write_pixel(uint8_t *at, uint32_t pixel) {
	if (var.bits_per_pixel == 32) {
		*(uint32_t *)at = pixel;
	} else {
		*(uint16_t *)at = pixel;
	}
}

static void put(int x, int y, colour c) {
	write_pixel(screen + place(x, y), encode(c));
}

/* the logo and the title: how many pixels, and how much of them is covered */
static void draw_logo(void) {
	int at = 0;
	const uint8_t *run = LOGO;
	for (int y = 0; y < HEIGHT; y++) {
		for (int x = 0; x < WIDTH; x++) {
			int alpha = 0;
			if (y >= LOGO_Y && y < LOGO_Y + LOGO_H && x >= LOGO_X && x < LOGO_X + LOGO_W) {
				if (at == run[0]) {
					run += 2;
					at = 0;
				}
				alpha = run[1];
				at++;
			}
			put(x, y, mix(BACKGROUND, LIGHT, alpha));
		}
	}
}

static int text_width(const char *text) {
	int width = 0;
	for (; *text; text++) {
		width += ADVANCE[(uint8_t)*text - 32];
	}
	return width;
}

static void draw_text(const char *text, colour c, int alpha) {
	static uint8_t line[TEXT_H][WIDTH];
	int left = (WIDTH - text_width(text)) / 2;
	memset(line, 0, sizeof(line));
	for (; *text; text++) {
		const uint8_t *glyph = GLYPHS + ((uint8_t)*text - 32) * GLYPH_W * TEXT_H;
		for (int y = 0; y < TEXT_H; y++) {
			for (int x = 0; x < GLYPH_W; x++) {
				int to = left + x - GLYPH_LEFT;
				if (to >= 0 && to < WIDTH && glyph[y * GLYPH_W + x] > line[y][to]) {
					line[y][to] = glyph[y * GLYPH_W + x];
				}
			}
		}
		left += ADVANCE[(uint8_t)*text - 32];
	}
	for (int y = 0; y < TEXT_H; y++) {
		for (int x = 0; x < WIDTH; x++) {
			put(x, TEXT_Y + y, mix(BACKGROUND, c, line[y][x] * alpha / 255));
		}
	}
}

/* how much of pixel x, y lies in a bar of this length with round ends */
static int covered(int x, int y, double length) {
	const double r = BAR_H / 2.;
	int inside = 0;
	for (int s = 0; s < 16; s++) {
		double px = x + (s % 4 + .5) / 4, py = y + (s / 4 + .5) / 4 - r;
		double cx = px < r ? r : px > length - r ? length - r : px;
		inside += (px - cx) * (px - cx) + py * py <= r * r;
	}
	return inside * 255 / 16;
}

/* whether column x of the bar is still as it was drawn */
static int untouched(int x) {
	return pixel_at(seen + place(BAR_X + x, BAR_Y + BAR_H / 2)) == drawn[x];
}

/* 0: another program has drawn there */
static int draw_bar(double percent, double ms) {
	double length = BAR_W * percent / 100;
	/* a light that runs along the bar, so a long step does not look stuck */
	double light = (ms / 1600 - (long long)(ms / 1600)) * (BAR_W + 240) - 120;
	if (length < BAR_H) {
		length = BAR_H;
	}
	for (int x = 0; watching && x < BAR_W; x++) {
		if (!untouched(x)) {
			return 0;
		}
	}
	for (int x = 0; x < BAR_W; x++) {
		double away = (x - light) / 80;
		int shine = away > -1 && away < 1 ? (int)(255 * (1 - away * away) * (1 - away * away)) : 0;
		colour fill = mix(FILL, LIGHT, shine);
		uint32_t pixels[BAR_H];
		uint8_t *at[BAR_H];
		for (int y = 0; y < BAR_H; y++) {
			colour c = mix(BACKGROUND, TRACK, covered(x, y, BAR_W));
			pixels[y] = encode(x <= length ? mix(c, fill, covered(x, y, length)) : c);
			at[y] = screen + place(BAR_X + x, BAR_Y + y);
		}
		/* right before drawing, with nothing left to work out in between */
		if (watching && !untouched(x)) {
			return 0;
		}
		for (int y = 0; y < BAR_H; y++) {
			write_pixel(at[y], pixels[y]);
		}
		drawn[x] = pixels[BAR_H / 2];
	}
	__sync_synchronize();
	return 1;
}

static int open_screen(const char *file) {
	struct fb_fix_screeninfo fix;
	size_t size;
	int fd;
	/* the boot can be this far before the screen's device is there */
	for (int tries = 0; (fd = open(file ? file : "/dev/fb0", O_RDWR | O_CLOEXEC)) < 0; tries++) {
		if (tries == 300 || finish) {
			return -1;
		}
		usleep(50 * 1000);
	}
	if (file) {
		var.xres = 480;
		var.yres = 800;
		var.bits_per_pixel = 32;
		var.red.offset = 16;
		var.green.offset = 8;
		var.red.length = var.green.length = var.blue.length = 8;
		stride = var.xres * 4;
		size = stride * var.yres;
	} else {
		if (ioctl(fd, FBIOGET_VSCREENINFO, &var) || ioctl(fd, FBIOGET_FSCREENINFO, &fix)) {
			return -1;
		}
		stride = fix.line_length;
		size = fix.smem_len;
		if ((var.bits_per_pixel != 32 && var.bits_per_pixel != 16) ||
		    (size_t)(var.yoffset + var.yres) * stride > size ||
		    !((var.xres >= HEIGHT && var.yres >= WIDTH) || (var.xres >= WIDTH && var.yres >= HEIGHT))) {
			errno = ENOTSUP;
			return -1;
		}
	}
	screen = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	if (screen == MAP_FAILED) {
		return -1;
	}
	if (file) {
		seen = screen;
	} else if ((fd = open("/dev/mem", O_RDONLY | O_SYNC | O_CLOEXEC)) >= 0) {
		void *memory = mmap(NULL, size, PROT_READ, MAP_SHARED, fd, fix.smem_start);
		seen = memory == MAP_FAILED ? NULL : memory;
	}
	return 0;
}

int main(int argc, char **argv) {
	struct sigaction action = {.sa_handler = on_finish};
	struct pollfd in = {STDIN_FILENO, POLLIN, 0};
	char input[256], text[128] = "", next[128] = "";
	size_t have = 0;
	double percent = 0, from = 0, to = 0, faded = 0, last;
	int alpha = 0, open = 1;

	sigaction(SIGUSR1, &action, NULL);
	if (open_screen(argc > 1 ? argv[1] : NULL)) {
		perror("bootscreen");
		return 1;
	}
	draw_logo();
	last = now_ms();
	while (open && !finish) {
		double now = now_ms(), passed = now - last;
		last = now;
		/* quickly to where the step starts, slowly through the step */
		if (percent < from) {
			percent += (from - percent) * passed / (passed + 220) + .002 * passed;
			percent = percent > from ? from : percent;
		} else {
			percent += (to - percent) * passed / (passed + 25000);
		}
		draw_bar(percent, now);
		if (strcmp(text, next) || alpha < 255) {
			/* the old text goes, the new one comes */
			faded += passed;
			if (strcmp(text, next)) {
				alpha = 255 - (int)(255 * faded / FADE_MS);
				if (alpha <= 0 || !*text) {
					strcpy(text, next);
					alpha = 0;
					faded = 0;
				}
			} else {
				alpha = (int)(255 * faded / FADE_MS);
			}
			alpha = alpha > 255 ? 255 : alpha;
			draw_text(text, MUTED, alpha);
		} else {
			faded = 0;
		}
		if (poll(&in, 1, FRAME_MS) > 0) {
			ssize_t got = read(STDIN_FILENO, input + have, sizeof(input) - 1 - have);
			if (got <= 0) {
				open = got < 0 && errno == EINTR;
				continue;
			}
			have += got;
			input[have] = 0;
			char *line = input, *end;
			while ((end = strchr(line, '\n')) != NULL) {
				int a, b, skip = 0;
				*end = 0;
				if (sscanf(line, "%d %d %n", &a, &b, &skip) >= 2 && skip) {
					from = a < 0 ? 0 : a > 100 ? 100 : a;
					to = b < from ? from : b > 100 ? 100 : b;
					size_t n = 0;
					for (const char *c = line + skip; *c && n < sizeof(next) - 1; c++) {
						if (*c >= 32 && *c < 127) {
							next[n++] = *c;
						}
					}
					next[n] = 0;
				}
				line = end + 1;
			}
			have = strlen(line);
			memmove(input, line, have + 1);
			if (have == sizeof(input) - 1) {
				have = 0;
			}
			usleep(FRAME_MS * 1000);
		}
	}
	/* as it will stay on the screen, not halfway through a fade */
	draw_text(finish ? LAST : next, MUTED, 255);
	draw_bar(percent, 0);
	watching = 1;
	for (double left = LAST_MS; finish && seen && left > 0; left -= FRAME_MS) {
		usleep(FRAME_MS * 1000);
		percent += (percent < 90 ? (92 - percent) * .15 : (99 - percent) * .003);
		if (!draw_bar(percent, now_ms())) {
			break;
		}
	}
	return 0;
}
