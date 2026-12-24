import '@testing-library/jest-dom/vitest';
import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, fireEvent, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/i18n';
import { getMyPcClientInfo, getMyPcKnownHosts } from '@/services/api';
import { RemoteConfigForm } from './RemoteConfigForm';

vi.mock('@/services/api', () => ({
  getMyPcClientInfo: vi.fn(),
  getMyPcKnownHosts: vi.fn(),
}));

const renderForm = (props = {}) =>
  render(
    <LanguageProvider>
      <RemoteConfigForm
        host=""
        onHostChange={vi.fn()}
        user=""
        onUserChange={vi.fn()}
        password=""
        onPasswordChange={vi.fn()}
        remoteDirBase=""
        onRemoteDirBaseChange={vi.fn()}
        modelName=""
        onModelNameChange={vi.fn()}
        modelType="linear"
        onModelTypeChange={vi.fn()}
        pythonPath=""
        onPythonPathChange={vi.fn()}
        {...props}
      />
    </LanguageProvider>,
  );

describe('RemoteConfigForm 密码管理器抑制', () => {
  beforeEach(() => {
    vi.unstubAllGlobals();
    window.localStorage.clear();
  });

  it('支持 CSS 遮罩（Safari/Chromium）时密码框为 type=text + -webkit-text-security 遮罩，不触发苹果保存/强密码提示', () => {
    vi.stubGlobal('CSS', { supports: () => true });
    const { container } = renderForm();
    const pwd = container.querySelector('input[data-form-type="other"]') as HTMLInputElement | null;
    expect(pwd).not.toBeNull();
    expect(pwd!.type).toBe('text');
    expect(pwd).toHaveAttribute('autocomplete', 'off');
    expect(pwd!.className).toContain('[-webkit-text-security:disc]');
    expect(pwd).toHaveAttribute('data-1p-ignore', 'true');
    expect(pwd).toHaveAttribute('data-lpignore', 'true');
    expect(pwd).toHaveAttribute('data-form-type', 'other');
  });

  it('不支持 CSS 遮罩的浏览器（Firefox）回退 type=password 保证密码不可见', () => {
    vi.stubGlobal('CSS', undefined);
    const { container } = renderForm();
    const pwd = container.querySelector('input[data-form-type="other"]') as HTMLInputElement | null;
    expect(pwd).not.toBeNull();
    expect(pwd!.type).toBe('password');
    expect(pwd).toHaveAttribute('autocomplete', 'off');
    expect(pwd!.className).not.toContain('[-webkit-text-security');
  });

  it('主机 IP 与用户名框 autocomplete=off，不被当作登录表单字段', () => {
    const { container } = renderForm();
    const grid = container.querySelector('.grid');
    const textInputs = grid ? Array.from(grid.querySelectorAll('input[type="text"]')) : [];
    expect(textInputs).toHaveLength(2);
    for (const el of textInputs) {
      expect(el).toHaveAttribute('autocomplete', 'off');
      expect(el).toHaveAttribute('autocapitalize', 'none');
      expect(el).toHaveAttribute('spellcheck', 'false');
    }
  });
});

describe('RemoteConfigForm 模型配置（compact=我这台电脑模式）', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('compact 模式仍显示模型名称输入框，输入触发 onModelNameChange', () => {
    const onModelNameChange = vi.fn();
    const { container } = renderForm({ compact: true, onModelNameChange });
    const inputs = Array.from(container.querySelectorAll('input[type="text"]'));
    // host/user 带 autocomplete=off，keyPath 的 placeholder 是 ~/.ssh/id_rsa；
    // 模型名称是 compact 模式下唯一「无 autocomplete 且非 keyPath」的文本输入
    const modelInput = inputs.find(
      (el) => !el.hasAttribute('autocomplete') &&
        el.getAttribute('placeholder') !== '~/.ssh/id_rsa',
    ) as HTMLInputElement;
    expect(modelInput).toBeTruthy();
    fireEvent.change(modelInput, { target: { value: 'pilot_mac' } });
    expect(onModelNameChange).toHaveBeenCalledWith('pilot_mac');
  });

  it('compact 模式显示模型类型下拉，选择触发 onModelTypeChange', () => {
    const onModelTypeChange = vi.fn();
    const { container } = renderForm({ compact: true, onModelTypeChange });
    const select = container.querySelector('select') as HTMLSelectElement | null;
    expect(select).not.toBeNull();
    expect(select!.value).toBe('linear');
    const options = Array.from(select!.options).map((o) => o.value);
    expect(options).toEqual(
      expect.arrayContaining(['linear', 'categorical', 'rnn', 'imu', 'behavior', 'localizer', '3d']));
    fireEvent.change(select!, { target: { value: 'categorical' } });
    expect(onModelTypeChange).toHaveBeenCalledWith('categorical');
  });

  it('compact 模式不显示远程目录/Python 路径（由环境探测自动填）', () => {
    const { container } = renderForm({ compact: true });
    const text = container.textContent || '';
    expect(text).not.toContain('~/projects');
  });
});

describe('RemoteConfigForm 局域网主机极简模式（minimal）', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('minimal 模式默认只有密码与一键获取，不渲染用户名/主机/私钥/模型字段', () => {
    const { container } = renderForm({ compact: true, minimal: true });

    // 密码框仍在
    expect(container.querySelector('input[type="password"]')).not.toBeNull();
    // 一键获取按钮仍在
    expect(
      screen.getByRole('button', { name: 'Detect' })
    ).toBeInTheDocument();
    // 默认无用户名输入框；主机/私钥/模型字段折叠
    expect(container.querySelectorAll('input[type="text"]')).toHaveLength(0);
    expect(container.querySelector('select')).toBeNull();
  });

  it('一键获取「无法自动获取用户名」时显示用户名输入框，可编辑并触发 onUserChange', async () => {
    const mockClientInfo = vi.mocked(getMyPcClientInfo);
    const mockKnownHosts = vi.mocked(getMyPcKnownHosts);
    mockClientInfo.mockResolvedValue({
      ip: '192.168.1.5',
      is_loopback: false,
      hostname: 'MacBook Pro (2)',
      username: '',
      verified: false,
      ssh: '',
    });
    mockKnownHosts.mockResolvedValue([]);
    const onUserChange = vi.fn();
    const { container } = renderForm({
      compact: true,
      minimal: true,
      password: 'pw',
      onUserChange,
    });

    expect(container.querySelectorAll('input[type="text"]')).toHaveLength(0);

    fireEvent.click(screen.getByRole('button', { name: 'Detect' }));

    await waitFor(() =>
      expect(
        container.querySelector('input[type="text"]')
      ).not.toBeNull()
    );
    const userInput = container.querySelector(
      'input[type="text"]'
    ) as HTMLInputElement;
    fireEvent.change(userInput, { target: { value: 'tony' } });
    expect(onUserChange).toHaveBeenCalledWith('tony');
  });

  it('一键获取命中连接记忆时不显示用户名输入框', async () => {
    const mockClientInfo = vi.mocked(getMyPcClientInfo);
    const mockKnownHosts = vi.mocked(getMyPcKnownHosts);
    mockClientInfo.mockResolvedValue({
      ip: '192.168.1.5',
      is_loopback: false,
      hostname: 'tonys-mac.local',
      username: '',
      verified: false,
      ssh: '',
    });
    mockKnownHosts.mockResolvedValue([
      {
        host: '192.168.1.5',
        user: 'tony',
        python_path: '/py',
        remote_dir_base: '~/p',
        last_used_at: 1,
        reachable: true,
        password: 'saved-pw',
        identity: 'tonys-mac.local',
      },
    ]);
    const { container } = renderForm({
      compact: true,
      minimal: true,
      password: 'pw',
    });

    fireEvent.click(screen.getByRole('button', { name: 'Detect' }));

    await waitFor(() =>
      expect(
        screen.getByText(
          'Connection details and saved password filled in from the saved record.'
        )
      ).toBeInTheDocument()
    );
    expect(container.querySelectorAll('input[type="text"]')).toHaveLength(0);
  });

  it('minimal 模式：host 已获取时展示只读目标摘要 user@host', () => {
    renderForm({
      compact: true,
      minimal: true,
      host: '192.168.1.5',
      user: 'tony',
    });
    expect(screen.getByTestId('mypc-target-summary')).toHaveTextContent(
      'tony@192.168.1.5'
    );
  });

  it('minimal 模式：host 为空时不渲染目标摘要', () => {
    renderForm({ compact: true, minimal: true });
    expect(screen.queryByTestId('mypc-target-summary')).toBeNull();
  });
});

describe('RemoteConfigForm 高级选项内嵌模式（bare）', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('bare 模式无卡片外壳/密码框/一键获取，渲染主机、用户名、私钥与模型字段', () => {
    const { container } = renderForm({ bare: true });

    expect(container.querySelector('input[type="password"]')).toBeNull();
    expect(
      screen.queryByRole('button', { name: 'Detect' })
    ).toBeNull();
    expect(container.textContent).not.toContain('trainer.myPcTraining');

    // 文本输入：host、user、keyPath、modelName 共 4 个
    const textInputs = Array.from(container.querySelectorAll('input[type="text"]'));
    expect(textInputs).toHaveLength(4);
    // 模型类型下拉仍在
    expect(container.querySelector('select')).not.toBeNull();
  });

  it('bare 模式编辑主机/用户名触发对应回调', () => {
    const onHostChange = vi.fn();
    const onUserChange = vi.fn();
    const { container } = renderForm({ bare: true, onHostChange, onUserChange });

    const inputs = Array.from(
      container.querySelectorAll('input[type="text"]')
    ) as HTMLInputElement[];
    // host 与 user 是带 autocomplete=off 的前两个文本输入
    const hostInput = inputs.find((el) => el.hasAttribute('autocomplete'));
    const userInput = inputs.filter((el) => el.hasAttribute('autocomplete'))[1];
    fireEvent.change(hostInput!, { target: { value: '192.168.1.9' } });
    fireEvent.change(userInput!, { target: { value: 'tony' } });
    expect(onHostChange).toHaveBeenCalledWith('192.168.1.9');
    expect(onUserChange).toHaveBeenCalledWith('tony');
  });
});

describe('RemoteConfigForm 一键获取：手填用户名验证闭环', () => {
  const mockedClientInfo = vi.mocked(getMyPcClientInfo);
  const mockedKnownHosts = vi.mocked(getMyPcKnownHosts);

  beforeEach(() => {
    vi.unstubAllGlobals();
    window.localStorage.clear();
    mockedClientInfo.mockReset();
    mockedKnownHosts.mockReset();
    mockedKnownHosts.mockResolvedValue([]);
  });

  it('手填用户名 + 密码验证通过：填入 whoami 用户名并提示已验证', async () => {
    mockedClientInfo.mockResolvedValue({
      ip: '192.0.2.10',
      is_loopback: false,
      hostname: 'MacBook Pro (2)',
      username: 'lyt',
      verified: true,
      ssh: 'ok',
    });
    const onUserChange = vi.fn();
    renderForm({ compact: true, user: 'lyt', password: 'secret', onUserChange });

    fireEvent.click(screen.getByRole('button', { name: 'Detect' }));

    await waitFor(() =>
      expect(mockedClientInfo).toHaveBeenCalledWith('secret', 'lyt'));
    await waitFor(() => expect(onUserChange).toHaveBeenCalledWith('lyt'));
    expect(
      await screen.findByText('Verified and filled in: lyt')
    ).toBeTruthy();
  });

  it('手填用户名验证失败：显示用户名+密码专用提示', async () => {
    mockedClientInfo.mockResolvedValue({
      ip: '192.0.2.10',
      is_loopback: false,
      hostname: 'MacBook Pro (2)',
      username: 'lyt',
      verified: false,
      ssh: 'auth_failed',
    });
    renderForm({ compact: true, user: 'lyt', password: 'secret' });

    fireEvent.click(screen.getByRole('button', { name: 'Detect' }));

    expect(
      await screen.findByText(
        'This username and password failed verification — check both and retry.'
      )
    ).toBeTruthy();
  });
});

describe('RemoteConfigForm 一键获取：连接记忆匹配与密码填充', () => {
  const mockClientInfo = vi.mocked(getMyPcClientInfo);
  const mockKnownHosts = vi.mocked(getMyPcKnownHosts);

  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
  });

  const clickDetect = () =>
    fireEvent.click(screen.getByRole('button', { name: 'Detect' }));

  it('按设备身份（hostname）命中历史记录：目标电脑换 IP 后仍连密码一起填', async () => {
    const onUserChange = vi.fn();
    const onPythonPathChange = vi.fn();
    const onPasswordChange = vi.fn();
    mockClientInfo.mockResolvedValue({
      ip: '192.0.2.77',
      is_loopback: false,
      hostname: 'tonys-mac.local',
      username: '',
      verified: false,
      ssh: '',
    });
    mockKnownHosts.mockResolvedValue([
      {
        host: '192.0.2.10', // 旧 IP，不可达，但身份匹配
        user: 'tony',
        python_path: '/py',
        remote_dir_base: '~/p',
        last_used_at: 1,
        reachable: false,
        password: 'saved-pw',
        identity: 'tonys-mac.local',
      },
    ]);
    renderForm({
      compact: true,
      onUserChange,
      onPythonPathChange,
      onPasswordChange,
    });

    clickDetect();

    await waitFor(() => expect(onPasswordChange).toHaveBeenCalledWith('saved-pw'));
    expect(onUserChange).toHaveBeenCalledWith('tony');
    expect(onPythonPathChange).toHaveBeenCalledWith('/py');
    expect(
      screen.getByText(
        'Connection details and saved password filled in from the saved record.'
      )
    ).toBeInTheDocument();
  });

  it('命中记录但无密码：不填密码，保持「密码需手填」提示', async () => {
    const onPasswordChange = vi.fn();
    mockClientInfo.mockResolvedValue({
      ip: '192.0.2.10',
      is_loopback: false,
      hostname: '',
      username: '',
      verified: false,
      ssh: '',
    });
    mockKnownHosts.mockResolvedValue([
      {
        host: '192.0.2.10',
        user: 'tony',
        python_path: '',
        remote_dir_base: '',
        last_used_at: 1,
        reachable: true,
        password: '',
        identity: '',
      },
    ]);
    renderForm({ compact: true, onPasswordChange });

    clickDetect();

    await waitFor(() =>
      expect(
        screen.getByText(
          'Connection details filled in from the saved record (password still needs to be entered).'
        )
      ).toBeInTheDocument()
    );
    expect(onPasswordChange).not.toHaveBeenCalled();
  });
});
