// common namespace: zh values are the full Chinese translation (top navigation
// items intentionally stay in English per project convention); en values are
// the full English translation of every entry.
export const common: { zh: Record<string, string>; en: Record<string, string> } = {
  zh: {
    // Layout top navigation
    'common.nav.tubManager': 'Tub Manager',
    'common.nav.trainer': 'Trainer',
    'common.nav.drive': 'Drive',
    'common.nav.pilotArena': 'Pilot Arena',
    'common.nav.carConnector': 'Car Connector',
    'common.nav.menu': '菜单',
    'common.nav.more': '更多入口',
    // App shell
    'common.app.somethingWentWrong': '出错了。',
    'common.app.failedToRefreshTub': '刷新 Tub 失败',
    'common.app.errorPrefix': '错误：{message}',
    'common.loading': '加载中',
    // ConfigLoader
    'common.configLoader.failedToLoad': '加载配置失败',
    'common.configLoader.failedToLoadFromDir': '从所选目录加载配置失败',
    'common.configLoader.title': '配置加载器',
    'common.configLoader.hoverSubtitle': '选择车辆目录',
    'common.configLoader.pathPlaceholder': '配置路径，例如 ~/projects/mycar',
    'common.configLoader.pathInputAria': '配置路径输入框',
    'common.configLoader.browse': '浏览',
    'common.configLoader.browseAria': '浏览配置目录',
    'common.configLoader.load': '加载',
    'common.configLoader.loadAria': '加载配置',
    'common.configLoader.configLoaded': '配置已加载：{path}',
    'common.configLoader.noConfig': '未加载配置',
    'common.configLoader.selectCarDirectory': '选择车辆目录',
    // FileBrowserModal
    'common.fileBrowser.selectDirectory': '选择目录',
    'common.fileBrowser.failedToLoad': '加载目录失败',
    'common.fileBrowser.loading': '加载中...',
    'common.fileBrowser.goBack': '返回',
    'common.fileBrowser.noDirectories': '未找到目录',
    'common.fileBrowser.cancel': '取消',
    'common.fileBrowser.selectCurrent': '选择当前目录',
    // SidePanel
    'common.sidePanel.loaders': '加载器',
    // GitHubLink
    'common.githubLink.label': 'DonkeyDrifter GitHub 仓库',
    // EnterButtons
    'common.enterButtons.donkey': 'Donkey',
    'common.enterButtons.donkeyTitle': '打开 Donkey 菜单页',
    'common.enterButtons.drifterConsole': 'Drifter Console',
    'common.enterButtons.drifterConsoleTitle': '打开 ESP32 Drifter Console',
    'common.enterButtons.scanning': '扫描中…',
    'common.enterButtons.consoleNotFound': '未在局域网中发现 Drifter Console 设备',
    'common.enterButtons.findCar': 'Find-DKC',
    'common.enterButtons.findCarTitle': '一键搜索局域网内的小车',
    'common.findCar.title': 'Find-DKC',
    'common.findCar.scanning': '正在扫描局域网…',
    'common.findCar.ddLabel': '本机 DonkeyDrifter',
    'common.findCar.esp32Label': '小车 ESP32',
    'common.findCar.notFound': '未发现小车，请确认 ESP32 已开机并与本机处于同一网络',
    // services/api.ts
    'common.unknownError': '未知错误',
    'common.cannotConnectBackend': '无法连接后端服务，请确认已执行 donkey web 并且后端端口可访问',
    'common.close': '关闭',
    // Empty（统一空状态组件）
    'common.empty.title': '暂无数据',
    'common.empty.hint': '加载或选择数据后在此显示',
  },
  en: {
    // Layout top navigation
    'common.nav.tubManager': 'Tub Manager',
    'common.nav.trainer': 'Trainer',
    'common.nav.drive': 'Drive',
    'common.nav.pilotArena': 'Pilot Arena',
    'common.nav.carConnector': 'Car Connector',
    'common.nav.menu': 'Menu',
    'common.nav.more': 'More',
    // App shell
    'common.app.somethingWentWrong': 'Something went wrong.',
    'common.app.failedToRefreshTub': 'Failed to refresh tub',
    'common.app.errorPrefix': 'Error: {message}',
    'common.loading': 'Loading',
    // ConfigLoader
    'common.configLoader.failedToLoad': 'Failed to load config',
    'common.configLoader.failedToLoadFromDir': 'Failed to load config from selected directory',
    'common.configLoader.title': 'Config Loader',
    'common.configLoader.hoverSubtitle': 'Select car directory',
    'common.configLoader.pathPlaceholder': 'Config path, e.g. ~/projects/mycar',
    'common.configLoader.pathInputAria': 'Config path input field',
    'common.configLoader.browse': 'Browse',
    'common.configLoader.browseAria': 'Browse configuration directory',
    'common.configLoader.load': 'Load',
    'common.configLoader.loadAria': 'Load configuration',
    'common.configLoader.configLoaded': 'Config loaded: {path}',
    'common.configLoader.noConfig': 'No config loaded',
    'common.configLoader.selectCarDirectory': 'Select Car Directory',
    // FileBrowserModal
    'common.fileBrowser.selectDirectory': 'Select Directory',
    'common.fileBrowser.failedToLoad': 'Failed to load directories',
    'common.fileBrowser.loading': 'Loading...',
    'common.fileBrowser.goBack': 'Go Back',
    'common.fileBrowser.noDirectories': 'No directories found',
    'common.fileBrowser.cancel': 'Cancel',
    'common.fileBrowser.selectCurrent': 'Select Current Directory',
    // SidePanel
    'common.sidePanel.loaders': 'Loaders',
    // GitHubLink
    'common.githubLink.label': 'DonkeyDrifter on GitHub',
    // EnterButtons
    'common.enterButtons.donkey': 'Donkey',
    'common.enterButtons.donkeyTitle': 'Open the Donkey menu page',
    'common.enterButtons.drifterConsole': 'Drifter Console',
    'common.enterButtons.drifterConsoleTitle': 'Open ESP32 Drifter Console',
    'common.enterButtons.scanning': 'Scanning…',
    'common.enterButtons.consoleNotFound': 'No Drifter Console device found on the LAN',
    'common.enterButtons.findCar': 'Find-DKC',
    'common.enterButtons.findCarTitle': 'Find the car on the LAN',
    'common.findCar.title': 'Find-DKC',
    'common.findCar.scanning': 'Scanning the LAN…',
    'common.findCar.ddLabel': 'This DonkeyDrifter (DD)',
    'common.findCar.esp32Label': 'Car ESP32',
    'common.findCar.notFound': 'No car found. Make sure the ESP32 is on and on the same network.',
    // services/api.ts
    'common.unknownError': 'Unknown error',
    'common.cannotConnectBackend': 'Cannot connect to the backend service. Please make sure donkey web is running and the backend port is accessible.',
    'common.close': 'Close',
    // Empty (shared empty-state component)
    'common.empty.title': 'Nothing here yet',
    'common.empty.hint': 'Load or select data to see it here',
  },
};
