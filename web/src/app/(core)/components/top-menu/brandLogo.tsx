'use client';

import React, { useEffect, useState } from 'react';

const TARGET_VISIBLE_HEIGHT_PX = 28;
const ALPHA_THRESHOLD = 8;

/** logo-site.png 实测：画布 1117×1034，可视图案 835×738，四周约 144px 透明留白。 */
const DEFAULT_LOGO_CROP: LogoCrop = {
  boxWidth: (TARGET_VISIBLE_HEIGHT_PX * 835) / 738,
  boxHeight: TARGET_VISIBLE_HEIGHT_PX,
  imgWidth: (TARGET_VISIBLE_HEIGHT_PX * 1117) / 738,
  imgHeight: (TARGET_VISIBLE_HEIGHT_PX * 1034) / 738,
  offsetX: (-TARGET_VISIBLE_HEIGHT_PX * 144) / 738,
  offsetY: (-TARGET_VISIBLE_HEIGHT_PX * 144) / 738,
};

interface LogoCrop {
  boxWidth: number;
  boxHeight: number;
  imgWidth: number;
  imgHeight: number;
  offsetX: number;
  offsetY: number;
}

interface BrandLogoProps {
  src: string;
}

const isDefaultLogo = (src: string) => src.includes('logo-site.png');

const fallbackCrop = (src: string): LogoCrop | null => (
  isDefaultLogo(src) ? DEFAULT_LOGO_CROP : null
);

const measureVisibleLogo = (img: HTMLImageElement): LogoCrop | null => {
  const width = img.naturalWidth;
  const height = img.naturalHeight;
  if (!width || !height) {
    return null;
  }

  try {
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    if (!ctx) {
      return null;
    }
    ctx.drawImage(img, 0, 0);
    const { data } = ctx.getImageData(0, 0, width, height);

    let minX = width;
    let minY = height;
    let maxX = -1;
    let maxY = -1;
    for (let y = 0; y < height; y += 1) {
      for (let x = 0; x < width; x += 1) {
        if (data[(y * width + x) * 4 + 3] > ALPHA_THRESHOLD) {
          if (x < minX) minX = x;
          if (y < minY) minY = y;
          if (x > maxX) maxX = x;
          if (y > maxY) maxY = y;
        }
      }
    }
    if (maxX < 0) {
      return null;
    }

    const visibleWidth = maxX - minX + 1;
    const visibleHeight = maxY - minY + 1;
    const scale = TARGET_VISIBLE_HEIGHT_PX / visibleHeight;
    return {
      boxWidth: visibleWidth * scale,
      boxHeight: TARGET_VISIBLE_HEIGHT_PX,
      imgWidth: width * scale,
      imgHeight: height * scale,
      offsetX: -minX * scale,
      offsetY: -minY * scale,
    };
  } catch {
    return null;
  }
};

/** 顶栏品牌 Logo：按可视图案高度收到 28px，裁掉图片自身透明留白。 */
const BrandLogo: React.FC<BrandLogoProps> = ({ src }) => {
  const [crop, setCrop] = useState<LogoCrop | null>(() => fallbackCrop(src));

  useEffect(() => {
    setCrop(fallbackCrop(src));
  }, [src]);

  const applyMeasure = (img: HTMLImageElement) => {
    const measured = measureVisibleLogo(img);
    if (measured) {
      setCrop(measured);
    }
  };

  if (!crop) {
    return (
      <img
        src={src}
        alt="logo"
        className="block h-7 w-auto max-w-24 shrink-0 object-contain"
        onLoad={(event) => applyMeasure(event.currentTarget)}
      />
    );
  }

  return (
    <span
      data-testid="portal-brand-logo"
      className="relative inline-block shrink-0 overflow-hidden"
      style={{ width: crop.boxWidth, height: crop.boxHeight }}
    >
      <img
        src={src}
        alt="logo"
        className="absolute max-w-none"
        style={{
          width: crop.imgWidth,
          height: crop.imgHeight,
          left: crop.offsetX,
          top: crop.offsetY,
        }}
        onLoad={(event) => applyMeasure(event.currentTarget)}
      />
    </span>
  );
};

export default BrandLogo;
