import React, { useState } from 'react';
import { Check, Cloud, Copy, Eye, EyeOff, Loader2 } from 'lucide-react';
import { SectionCardTitle } from '../ui/SectionCardTitle';
import { useStore } from '../../store/useStore';
import { getMyPcClientInfo, getMyPcKnownHosts } from '../../services/api';
import { useTranslation } from '@/i18n';
import { MODEL_TYPES } from './modelTypes';

interface RemoteConfigFormProps {
  titleKey?: string;
  icon?: React.ReactNode;
  /** 精简模式：隐藏远程目录/Python 路径（由探测/连接记忆自动填）。 */
  compact?: boolean;
  /** 极简模式（局域网主机可见卡片）：只显示密码 + 一键获取，其余字段折叠进高级选项。 */
  minimal?: boolean;
  /** 无外壳模式（嵌在高级选项里）：只渲染主机/用户/私钥/模型字段，无卡片、标题、密码与一键获取。 */
  bare?: boolean;
  host: string;
  onHostChange: (v: string) => void;
  user: string;
  onUserChange: (v: string) => void;
  password: string;
  onPasswordChange: (v: string) => void;
  remoteDirBase: string;
  onRemoteDirBaseChange: (v: string) => void;
  modelName: string;
  onModelNameChange: (v: string) => void;
  /** 模型类型（linear/categorical/...），远程训练命令 --type 参数 */
  modelType: string;
  onModelTypeChange: (v: string) => void;
  pythonPath: string;
  onPythonPathChange: (v: string) => void;
  /** SSH 私钥路径（可选，留空用密码认证） */
  keyPath?: string;
  onKeyPathChange?: (v: string) => void;
}

const SSH_ENABLE_CMD = 'sudo systemsetup -setremotelogin on';

export const RemoteConfigForm: React.FC<RemoteConfigFormProps> = ({
  titleKey = 'trainer.cloudTraining',
  icon = <Cloud className="w-5 h-5" />,
  compact = false,
  minimal = false,
  bare = false,
  host,
  onHostChange,
  user,
  onUserChange,
  password,
  onPasswordChange,
  remoteDirBase,
  onRemoteDirBaseChange,
  modelName,
  onModelNameChange,
  modelType,
  onModelTypeChange,
  pythonPath,
  onPythonPathChange,
  keyPath = '',
  onKeyPathChange,
}) => {
  const { t } = useTranslation();
  const { configPath } = useStore();
  const [allLoading, setAllLoading] = useState(false);
  const [allHint, setAllHint] = useState<{ text: string; className: string } | null>(null);
  const [allHint2, setAllHint2] = useState<{ text: string; className: string } | null>(null);
  const [showPassword, setShowPassword] = useState(false);
  // 用户名输入框条件显示：默认隐藏（极简卡片只有密码+一键获取），
  // 一键获取「无法自动获取用户名」时才出现，供用户手填
  const [showUserInput, setShowUserInput] = useState(false);
  const [showSshGuide, setShowSshGuide] = useState(false);
  const [copied, setCopied] = useState(false);

  // Safari 对 type=password + 邻近用户名框必然弹「存储密码」提示（无视 autocomplete），
  // 故恒用 type=text：隐藏态以 -webkit-text-security 遮罩（Safari/Chromium 支持）；
  // 不支持遮罩的浏览器（Firefox 等）回退 type=password 保证密码不可见。
  const maskSupported =
    typeof CSS !== 'undefined' &&
    typeof CSS.supports === 'function' &&
    CSS.supports('-webkit-text-security', 'disc');
  const passwordInputType = showPassword || maskSupported ? 'text' : 'password';

  const handleAutoFillAll = async () => {
    setAllLoading(true);
    setAllHint(null);
    setAllHint2(null);
    setShowSshGuide(false);
    setShowUserInput(false);
    try {
      const info = await getMyPcClientInfo(password || undefined, user.trim() || undefined);
      if (info.is_loopback || !info.ip) {
        setAllHint({ text: t('trainer.autoFillLoopback'), className: 'text-amber-400' });
        return;
      }
      onHostChange(info.ip);
      // IP 填入后固定给一行绿色反馈
      setAllHint({ text: t('trainer.autoFillApplied', { value: info.ip }), className: 'text-green-400' });
      try {
        const known = await getMyPcKnownHosts();
        // 匹配优先级：设备身份（mDNS 主机名，换 IP 后仍命中）> IP 精确 > 22 端口可达
        const match =
          (info.hostname
            ? known.find((k) => k.identity && k.identity === info.hostname)
            : undefined) ||
          known.find((k) => k.host === info.ip) ||
          known.find((k) => k.reachable);
        if (match) {
          onUserChange(match.user);
          if (match.python_path) onPythonPathChange(match.python_path);
          if (match.password) onPasswordChange(match.password);
          setAllHint2({
            text: t(
              match.password
                ? 'trainer.autoFillFromHistoryWithPassword'
                : 'trainer.autoFillFromHistory'
            ),
            className: 'text-green-400',
          });
          return;
        }
      } catch {
        // Known-hosts lookup failed; fall through to the client-info result.
      }
      if (info.verified && info.username) {
        onUserChange(info.username);
        setAllHint2({ text: t('trainer.autoFillVerified', { value: info.username }), className: 'text-green-400' });
      } else if (!password) {
        // 未填密码时无法 SSH 验证用户名，只提示一行：需要先填密码
        setAllHint2({ text: t('trainer.autoFillNeedPassword'), className: 'text-amber-400' });
      } else if (info.ssh === 'unreachable') {
        setAllHint2({ text: t('trainer.autoFillNoSsh'), className: 'text-amber-400' });
        setShowSshGuide(true);
      } else if (info.ssh === 'auth_failed') {
        setAllHint2({
          text: t(user.trim() ? 'trainer.autoFillAuthFailedUser' : 'trainer.autoFillAuthFailed'),
          className: 'text-red-400',
        });
      } else {
        // 获取用户名失败：显示用户名输入框，用户手填后可再点一键获取验证
        setShowUserInput(true);
        setAllHint2({ text: t('trainer.autoFillNoUser'), className: 'text-amber-400' });
      }
    } catch {
      setAllHint({ text: t('trainer.autoFillFailed'), className: 'text-red-400' });
    } finally {
      setAllLoading(false);
    }
  };

  const handleCopySshCmd = async () => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(SSH_ENABLE_CMD);
      } else {
        const textarea = document.createElement('textarea');
        textarea.value = SSH_ENABLE_CMD;
        textarea.style.position = 'fixed';
        textarea.style.opacity = '0';
        document.body.appendChild(textarea);
        textarea.select();
        document.execCommand('copy');
        document.body.removeChild(textarea);
      }
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Copy failed; leave the command visible for manual selection.
    }
  };

  // 高级选项内嵌（bare）：无外壳，只渲染主机/用户/私钥/模型字段；
  // 密码与一键获取留在外层可见卡片（minimal）里
  if (bare) {
    return (
      <>
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
          <div className="space-y-1">
            <label className="text-xs text-zinc-500">{t('trainer.host')}</label>
            <input
              type="text"
              value={host}
              onChange={(e) => onHostChange(e.target.value)}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              placeholder={t('trainer.hostPlaceholder')}
              className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
            />
          </div>
          <div className="space-y-1">
            <label className="text-xs text-zinc-500">{t('trainer.user')}</label>
            <input
              type="text"
              value={user}
              onChange={(e) => onUserChange(e.target.value)}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              placeholder={t('trainer.userPlaceholder')}
              className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
            />
          </div>
        </div>

        <div className="space-y-1">
          <label className="text-xs text-zinc-500">{t('trainer.keyPath')}</label>
          <input
            type="text"
            value={keyPath}
            placeholder="~/.ssh/id_rsa"
            onChange={(e) => onKeyPathChange?.(e.target.value)}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          />
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
          <div className="space-y-1">
            <label className="text-xs text-zinc-500">{t('trainer.modelName')}</label>
            <input
              type="text"
              value={modelName}
              onChange={(e) => onModelNameChange(e.target.value)}
              placeholder={t('trainer.modelNamePlaceholder')}
              className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
            />
          </div>
          <div className="space-y-1">
            <label className="text-xs text-zinc-500">{t('trainer.modelType')}</label>
            <select
              value={modelType}
              onChange={(e) => onModelTypeChange(e.target.value)}
              className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
            >
              {MODEL_TYPES.map((type) => (
                <option key={type} value={type}>{type}</option>
              ))}
            </select>
          </div>
        </div>
      </>
    );
  }

  return (
    <div className="bg-zinc-900 border border-zinc-800 rounded-lg p-4 space-y-4">
      <div className="flex items-center justify-between gap-2">
        <SectionCardTitle
          icon={icon}
          title={t(titleKey)}
        />
        {(compact || minimal) && (
          <button
            type="button"
            onClick={handleAutoFillAll}
            disabled={allLoading}
            className="px-3 py-1.5 rounded-md text-sm font-medium bg-cyan-600 hover:bg-cyan-700 text-white disabled:opacity-50 inline-flex items-center gap-1.5 shrink-0"
          >
            {allLoading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            {t('trainer.autoFill')}
          </button>
        )}
      </div>
      {allHint && <p className={`text-xs ${allHint.className}`}>{allHint.text}</p>}
      {allHint2 && <p className={`text-xs ${allHint2.className}`}>{allHint2.text}</p>}

      {/* 极简模式：主机自动获取、只读展示目标 */}
      {minimal && host && (
        <p
          data-testid="mypc-target-summary"
          className="text-xs text-zinc-500 font-mono truncate"
          title={user ? `${user}@${host}` : host}
        >
          {user ? `${user}@${host}` : host}
        </p>
      )}

      {/* 用户名输入框仅在「无法自动获取用户名」时出现，供用户手填 */}
      {minimal && showUserInput && (
        <div className="space-y-1">
          <label className="text-xs text-zinc-500">{t('trainer.user')}</label>
          <input
            type="text"
            value={user}
            onChange={(e) => onUserChange(e.target.value)}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            placeholder={t('trainer.userPlaceholder')}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          />
        </div>
      )}

      {!minimal && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <div className="space-y-1">
          <label className="text-xs text-zinc-500">{t('trainer.host')}</label>
          <input
            type="text"
            value={host}
            onChange={(e) => onHostChange(e.target.value)}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            placeholder={t('trainer.hostPlaceholder')}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          />
        </div>
        <div className="space-y-1">
          <label className="text-xs text-zinc-500">{t('trainer.user')}</label>
          <input
            type="text"
            value={user}
            onChange={(e) => onUserChange(e.target.value)}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            placeholder={t('trainer.userPlaceholder')}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          />
        </div>
      </div>
      )}

      <div className="space-y-1">
        <label className="text-xs text-zinc-500">{t('trainer.password')}</label>
        <div className="relative">
          <input
            type={passwordInputType}
            value={password}
            onChange={(e) => onPasswordChange(e.target.value)}
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="off"
            spellCheck={false}
            data-1p-ignore="true"
            data-lpignore="true"
            data-form-type="other"
            placeholder={t('trainer.passwordPlaceholder')}
            className={`w-full bg-zinc-950 border border-zinc-800 rounded px-3 py-2 pr-9 text-sm text-zinc-200 placeholder:text-zinc-700 focus:outline-none focus:border-cyan-600${maskSupported && !showPassword ? ' [-webkit-text-security:disc]' : ''}`}
          />
          <button
            type="button"
            onClick={() => setShowPassword((v) => !v)}
            aria-label={t(showPassword ? 'trainer.hidePassword' : 'trainer.showPassword')}
            title={t(showPassword ? 'trainer.hidePassword' : 'trainer.showPassword')}
            className="absolute right-2 top-1/2 -translate-y-1/2 text-zinc-500 hover:text-zinc-300 transition-colors"
          >
            {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
          </button>
        </div>
        {showSshGuide && (
          <>
            <p className="text-xs text-zinc-500">{t('trainer.enableSshGuide')}</p>
            <div className="flex items-center gap-2 bg-zinc-950 border border-zinc-800 rounded px-2.5 py-1.5">
              <code className="flex-1 text-xs text-amber-300 font-mono select-all">{SSH_ENABLE_CMD}</code>
              <button
                type="button"
                onClick={handleCopySshCmd}
                className="text-xs text-cyan-400 hover:text-cyan-300 inline-flex items-center gap-1"
              >
                {copied ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
                {copied ? t('trainer.copied') : t('trainer.copyCommand')}
              </button>
            </div>
          </>
        )}
      </div>

      {!minimal && (
        <div className="space-y-1">
          <label className="text-xs text-zinc-500">{t('trainer.keyPath')}</label>
          <input
            type="text"
            value={keyPath}
            placeholder="~/.ssh/id_rsa"
            onChange={(e) => onKeyPathChange?.(e.target.value)}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          />
        </div>
      )}

      {!compact && !minimal && (
        <>
          <div className="space-y-1">
            <label className="text-xs text-zinc-500">{t('trainer.remoteDirBase')}</label>
            <input
              type="text"
              value={remoteDirBase}
              onChange={(e) => onRemoteDirBaseChange(e.target.value)}
              className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
            />
          </div>

          <div className="space-y-1">
            <label className="text-xs text-zinc-500">{t('trainer.pythonPath')}</label>
            <input
              type="text"
              value={pythonPath}
              onChange={(e) => onPythonPathChange(e.target.value)}
              className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
            />
          </div>
        </>
      )}

      {/* 模型配置：compact（我这台电脑）与完整（云端）模式都显示；minimal 折叠进高级选项 */}
      {!minimal && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
          <div className="space-y-1">
            <label className="text-xs text-zinc-500">{t('trainer.modelName')}</label>
            <input
              type="text"
              value={modelName}
              onChange={(e) => onModelNameChange(e.target.value)}
              placeholder={t('trainer.modelNamePlaceholder')}
              className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
            />
          </div>
          <div className="space-y-1">
            <label className="text-xs text-zinc-500">{t('trainer.modelType')}</label>
            <select
              value={modelType}
              onChange={(e) => onModelTypeChange(e.target.value)}
              className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
            >
              {MODEL_TYPES.map((type) => (
                <option key={type} value={type}>{type}</option>
              ))}
            </select>
          </div>
        </div>
      )}

      <div className="text-xs text-zinc-600">{t('trainer.workingDir', { path: configPath })}</div>
    </div>
  );
};
