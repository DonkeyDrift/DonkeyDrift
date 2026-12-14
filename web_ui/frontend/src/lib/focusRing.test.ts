import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { INPUT_MODALITY_ATTR } from './inputModality';

/**
 * 全局焦点环规则的契约断言（Issue #741）。
 *
 * jsdom 不支持 :focus-visible 伪类匹配与级联计算，几何/计算样式验证在
 * 内置浏览器里做；这里锁定 index.css 的规则文本，防止后续改动把
 * 「鼠标态隐藏、键盘态保留、文本输入框排除」三者之一悄悄删掉。
 */
const css = readFileSync(resolve(__dirname, '..', 'index.css'), 'utf8');

describe('全局 :focus-visible 焦点环规则契约', () => {
  it('键盘态：保留 accent 焦点环（UI_DESIGN §7 不得移除轮廓而无替代）', () => {
    expect(css).toMatch(/:focus-visible\s*\{\s*outline:\s*2px solid var\(--accent\);/);
  });

  it('鼠标/触控态：非文本控件隐藏外圈（Safari 点击 button 也匹配 :focus-visible）', () => {
    const pointerRule = new RegExp(
      `html\\[${INPUT_MODALITY_ATTR}='pointer'\\] :focus-visible` +
        `:not\\(input\\):not\\(textarea\\):not\\(select\\):not\\(\\[contenteditable='true'\\]\\)\\s*\\{\\s*outline:\\s*none;`
    );
    expect(css).toMatch(pointerRule);
  });

  it('浏览器原生判定为非键盘聚焦时（:focus 但非 :focus-visible）无外圈', () => {
    expect(css).toMatch(/:focus:not\(:focus-visible\)\s*\{\s*outline:\s*none;/);
  });
});
