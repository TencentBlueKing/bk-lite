// @vitest-environment jsdom

import * as THREE from "three";
import { describe, expect, it, vi } from "vitest";

import { buildRoomShell, disposeObject3D } from "../room3DMeshes";

describe("room shell windows", () => {
  it("keeps each glass and frame in order with separate geometry and shared materials", () => {
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    const shell = buildRoomShell(new THREE.Scene(), 12, 16);
    const windows = shell.children.slice(-8);

    expect(windows.map((child) => child.name)).toEqual([
      "room-window",
      "room-window-frame",
      "room-window-inner",
      "room-window-inner-frame",
      "room-window",
      "room-window-frame",
      "room-window-inner",
      "room-window-inner-frame",
    ]);
    expect(windows.map((child) => child.position.x)).toEqual([
      -3.24, -3.24, -3.24, -3.24, 3.24, 3.24, 3.24, 3.24,
    ]);
    expect(windows.map((child) => child.position.z)).toEqual([
      8.035, 8.052, 7.945, 7.928, 8.035, 8.052, 7.945, 7.928,
    ]);
    const frames = windows.filter((child) => child instanceof THREE.Group);
    expect(frames.map((frame) => frame.children.length)).toEqual([6, 6, 6, 6]);
    const glass = windows.filter((child) => child instanceof THREE.Mesh);
    expect(glass.map((panel) => (panel.geometry as THREE.BoxGeometry).parameters)).toEqual(
      Array.from({ length: 4 }, () => ({
        width: 1.24,
        height: 0.64,
        depth: 0.032,
        widthSegments: 1,
        heightSegments: 1,
        depthSegments: 1,
      })),
    );
    expect(new Set(glass.map((panel) => panel.geometry)).size).toBe(4);
    expect(new Set(glass.map((panel) => panel.material)).size).toBe(1);

    disposeObject3D(shell);
    vi.restoreAllMocks();
  });
});
