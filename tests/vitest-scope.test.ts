// Copyright (c) 2026 Michael Wroblewski / ShivaCore / A-TownChain-Okosystems. Apache-2.0
import { describe, expect, it } from "vitest";

import config from "../vite.config";

/**
 * Regressionstest fuer den Scope des Root-Workspace.
 *
 * Ausgangsbefund (Hub-Gate javascript-projects, Run 49617957422): der Root-Lauf
 * sammelte fremde Suiten ein und scheiterte an
 * `ReferenceError: document is not defined` (aistudio ohne jsdom) sowie
 * `Cannot find module 'hardhat'` (Solidity-Test unter wiki/).
 * Dieser Test haelt die Abgrenzung fest, damit sie nicht still zurueckfaellt.
 */
describe("vitest scope", () => {
  const test = (config as { test?: { include?: string[]; exclude?: string[] } }).test;

  it("beschraenkt die Sammlung auf tests/", () => {
    expect(test?.include).toEqual(["tests/**/*.{test,spec}.{ts,tsx,js,jsx}"]);
  });

  it("schliesst fremde Suiten aus", () => {
    for (const pattern of ["aistudio/**", "docs/archive/**", "wiki/**"]) {
      expect(test?.exclude ?? []).toContain(pattern);
    }
  });
});
