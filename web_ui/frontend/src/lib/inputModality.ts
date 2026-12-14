/**
 * 输入方式追踪（Issue #741）：在 <html> 上维护 data-input-modality
 * = "pointer" | "keyboard"，供 CSS 决定是否显示全局 :focus-visible 焦点环。
 *
 * 为什么需要：Safari/WebKit 下鼠标点击 <button> 也会匹配 :focus-visible，
 * 点完按钮外圈蓝框一直残留。键盘用户仍需要焦点环定位，所以只在
 * 最近一次输入来自鼠标/触控时隐藏（index.css 据此标记隐藏）。
 *
 * 用 pointerdown 而非 click：pointerdown 先于焦点变化，标记在元素
 * 获得 :focus 之前就已就位。
 */

let installed = false

export const INPUT_MODALITY_ATTR = 'data-input-modality'
export type InputModality = 'pointer' | 'keyboard'

export function setInputModality(modality: InputModality): void {
  document.documentElement.setAttribute(INPUT_MODALITY_ATTR, modality)
}

export function installInputModalityTracker(): () => void {
  if (installed || typeof document === 'undefined') {
    return () => {}
  }
  installed = true

  const onPointerDown = () => setInputModality('pointer')
  // 只在真正用于导航/操作的按键上切回 keyboard；鼠标点击后若在页面上
  // 按了修饰键（如 Cmd+Tab 切窗口）不应误判为键盘导航
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return
    setInputModality('keyboard')
  }

  document.addEventListener('pointerdown', onPointerDown, true)
  document.addEventListener('keydown', onKeyDown, true)
  setInputModality('keyboard')

  return () => {
    document.removeEventListener('pointerdown', onPointerDown, true)
    document.removeEventListener('keydown', onKeyDown, true)
    document.documentElement.removeAttribute(INPUT_MODALITY_ATTR)
    installed = false
  }
}
