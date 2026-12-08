/**
 * 合成图配色。发起方按下标取色，不改。
 * 另一张图的系列要和已用颜色在色相上分开：默认色板里第二种绿距第一绿约 24°，
 * 青距蓝约 43°，紫距蓝约 46°。36° 刚好拦住同色系，又留得下青和紫。
 * 色板里同一颜色的半透明行不参与分配。
 */
const HUE_GAP_DEGREES = 36;
const CHROMA_FLOOR = 0.04;
const GRAY_DELTA_E = 0.08;
const SYNTHETIC_LIGHTNESS = 0.62;
const SYNTHETIC_CHROMA = 0.13;

interface ParsedColor {
  r: number;
  g: number;
  b: number;
  a: number;
  opaque: boolean;
  L: number;
  aLab: number;
  bLab: number;
  C: number;
  H: number;
}

const linearSrgb = (channel: number) => {
  const value = channel / 255;
  return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
};

const rgbToOklab = (r: number, g: number, b: number) => {
  const red = linearSrgb(r);
  const green = linearSrgb(g);
  const blue = linearSrgb(b);
  const l = 0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue;
  const m = 0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue;
  const s = 0.0883024619 * red + 0.2817188374 * green + 0.6299787005 * blue;
  const lRoot = Math.cbrt(l);
  const mRoot = Math.cbrt(m);
  const sRoot = Math.cbrt(s);
  const L = 0.2104542553 * lRoot + 0.7936177850 * mRoot - 0.0040720468 * sRoot;
  const aLab = 1.9779984951 * lRoot - 2.4285922050 * mRoot + 0.4505937099 * sRoot;
  const bLab = 0.0259040371 * lRoot + 0.7827717662 * mRoot - 0.8086757660 * sRoot;
  const C = Math.hypot(aLab, bLab);
  let H = Math.atan2(bLab, aLab) * (180 / Math.PI);
  if (H < 0) H += 360;
  return { L, aLab, bLab, C, H };
};

const srgbChannel = (value: number) => {
  const clamped = Math.min(1, Math.max(0, value));
  const encoded = clamped <= 0.0031308
    ? 12.92 * clamped
    : 1.055 * clamped ** (1 / 2.4) - 0.055;
  return Math.round(Math.min(1, Math.max(0, encoded)) * 255);
};

const oklchToHex = (L: number, C: number, H: number) => {
  const hue = (H * Math.PI) / 180;
  const a = C * Math.cos(hue);
  const b = C * Math.sin(hue);
  const lRoot = L + 0.3963377774 * a + 0.2158037573 * b;
  const mRoot = L - 0.1055613458 * a - 0.0638541728 * b;
  const sRoot = L - 0.0894841775 * a - 1.2914855480 * b;
  const l = lRoot ** 3;
  const m = mRoot ** 3;
  const s = sRoot ** 3;
  const red = srgbChannel(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s);
  const green = srgbChannel(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s);
  const blue = srgbChannel(-0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s);
  const hex = (channel: number) => channel.toString(16).padStart(2, '0');
  return `#${hex(red)}${hex(green)}${hex(blue)}`.toUpperCase();
};

const parseColor = (input: string): ParsedColor | null => {
  const text = input.trim();
  let r = 0;
  let g = 0;
  let b = 0;
  let a = 1;
  const hex = /^#([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$/i.exec(text);
  if (hex) {
    const raw = hex[1] ?? '';
    const full = raw.length === 3
      ? raw.split('').map((channel) => channel + channel).join('')
      : raw;
    r = Number.parseInt(full.slice(0, 2), 16);
    g = Number.parseInt(full.slice(2, 4), 16);
    b = Number.parseInt(full.slice(4, 6), 16);
    a = full.length === 8 ? Number.parseInt(full.slice(6, 8), 16) / 255 : 1;
  } else {
    const functional = /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)$/i.exec(text);
    if (!functional) return null;
    r = Number(functional[1]);
    g = Number(functional[2]);
    b = Number(functional[3]);
    a = functional[4] == null ? 1 : Number(functional[4]);
  }
  if (![r, g, b, a].every((channel) => Number.isFinite(channel))) return null;
  return {
    r, g, b, a,
    opaque: a >= 0.999,
    ...rgbToOklab(r, g, b),
  };
};

const hueDelta = (left: number, right: number) => {
  const delta = Math.abs(left - right) % 360;
  return Math.min(delta, 360 - delta);
};

const deltaE = (left: ParsedColor, right: ParsedColor) => Math.hypot(
  left.L - right.L,
  left.aLab - right.aLab,
  left.bLab - right.bLab,
);

const sameRgb = (left: ParsedColor, right: ParsedColor) => (
  left.r === right.r && left.g === right.g && left.b === right.b
);

/** 色值相同，或色相（低饱和时改看 OKLab 距离）太近。 */
export const composedColorsTooClose = (left: string, right: string): boolean => {
  const parsedLeft = parseColor(left);
  const parsedRight = parseColor(right);
  if (!parsedLeft || !parsedRight) return false;
  if (sameRgb(parsedLeft, parsedRight)) return true;
  if (parsedLeft.C < CHROMA_FLOOR || parsedRight.C < CHROMA_FLOOR) {
    return deltaE(parsedLeft, parsedRight) < GRAY_DELTA_E;
  }
  return hueDelta(parsedLeft.H, parsedRight.H) < HUE_GAP_DEGREES;
};

const conflicts = (candidate: ParsedColor, used: readonly ParsedColor[]) => (
  used.some((color) => sameRgb(candidate, color) || (
    candidate.C < CHROMA_FLOOR || color.C < CHROMA_FLOOR
      ? deltaE(candidate, color) < GRAY_DELTA_E
      : hueDelta(candidate.H, color.H) < HUE_GAP_DEGREES
  ))
);

const synthesize = (preferred: ParsedColor | null, used: readonly ParsedColor[]) => {
  const start = preferred && preferred.C >= CHROMA_FLOOR ? preferred.H : 270;
  for (let step = 1; step <= 24; step += 1) {
    const hex = oklchToHex(SYNTHETIC_LIGHTNESS, SYNTHETIC_CHROMA, (start + step * 24) % 360);
    const parsed = parseColor(hex);
    if (parsed?.opaque && !conflicts(parsed, used)) return hex;
  }
  return oklchToHex(SYNTHETIC_LIGHTNESS, SYNTHETIC_CHROMA, (start + 180) % 360);
};

const paletteColor = (palette: readonly string[], index: number) => (
  palette[index % Math.max(palette.length, 1)] ?? '#000000'
);

/**
 * 发起方保持色板原顺序。另一张图从自己的下标往后找，
 * 直到和已用颜色（发起方 + 已分配的系列）差得够开。
 * 半透明色不选。色板用尽时转出色相更远的不透明新颜色，不退回冲突色。
 */
export const assignComposedSeriesColors = (
  initiatorCount: number,
  partnerCount: number,
  palette: readonly string[],
): [string[], string[]] => {
  const initiator = Array.from({ length: initiatorCount }, (_, index) => paletteColor(palette, index));
  const used = initiator.flatMap((color) => {
    const parsed = parseColor(color);
    return parsed ? [parsed] : [];
  });
  const partner = Array.from({ length: partnerCount }, (_, index) => {
    const length = palette.length;
    if (length > 0) {
      for (let step = 0; step < length; step += 1) {
        const color = palette[(index + step) % length] ?? '';
        const parsed = parseColor(color);
        if (!parsed?.opaque || conflicts(parsed, used)) continue;
        used.push(parsed);
        return color;
      }
    }
    const created = synthesize(parseColor(paletteColor(palette, index)), used);
    const parsed = parseColor(created);
    if (parsed) used.push(parsed);
    return created;
  });
  return [initiator, partner];
};
