import React, { useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Menu, Search, SquareTerminal } from 'lucide-react';
import { useTranslation } from '@/i18n';
import { FindCarModal } from './FindCarModal';

// 高级入口的导航链接样式（Issue #175）：融入导航行、去掉胶囊外壳，但用
// 更小字号 + 更淡颜色 + 图标做弱化处理，一眼可辨为不常用的高级选项；
// 外链入口不做路由激活态；Car Connector 复用同一样式（见 Layout.tsx）。
export const entryLinkCls =
  'flex items-center gap-1 text-xs font-medium text-zinc-500 hover:text-zinc-300 transition-colors whitespace-nowrap cursor-pointer py-2.5';

export const DonkeyEntryLink: React.FC = () => {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  const active = pathname === '/donkey';
  // Donkey 菜单（launcher :8090）改为在当前标签页内嵌显示，与 Drifter Console 一致；
  // 处于 /donkey 时按流程导航的激活态高亮蓝色（text-cyan-500）。
  return (
    <Link
      to="/donkey"
      title={t('common.enterButtons.donkeyTitle')}
      className={
        active
          ? 'flex items-center gap-1 text-xs font-medium text-cyan-500 hover:text-cyan-400 transition-colors whitespace-nowrap cursor-pointer py-2.5'
          : entryLinkCls
      }
    >
      <Menu className="w-3.5 h-3.5 shrink-0" />
      {t('common.enterButtons.donkey')}
    </Link>
  );
};

export const DrifterConsoleEntryLink: React.FC = () => {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  const active = pathname === '/console';
  // Issue #234：改为在当前标签页内进入 DD 内嵌 Drifter Console 页面，不再跳新标签页；
  // 处于 /console 时按流程导航的激活态高亮蓝色（text-cyan-500）。
  return (
    <Link
      to="/console"
      title={t('common.enterButtons.drifterConsoleTitle')}
      className={
        active
          ? 'flex items-center gap-1 text-xs font-medium text-cyan-500 hover:text-cyan-400 transition-colors whitespace-nowrap cursor-pointer py-2.5'
          : entryLinkCls
      }
    >
      <SquareTerminal className="w-3.5 h-3.5 shrink-0" />
      {t('common.enterButtons.drifterConsole')}
    </Link>
  );
};

export const FindCarEntryLink: React.FC<{ className?: string }> = ({ className }) => {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} title={t('common.enterButtons.findCarTitle')} className={className ?? entryLinkCls}>
        <Search className="w-3.5 h-3.5 shrink-0" />
        {t('common.enterButtons.findCar')}
      </button>
      <FindCarModal open={open} onClose={() => setOpen(false)} />
    </>
  );
};
