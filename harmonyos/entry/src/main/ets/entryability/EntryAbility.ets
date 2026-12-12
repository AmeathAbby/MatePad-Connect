import { UIAbility, Want } from '@kit.AbilityKit';
import { window } from '@kit.ArkUI';

export default class EntryAbility extends UIAbility {
  onCreate(want: Want): void {
    this.updateSession(want);
  }

  onNewWant(want: Want): void {
    this.updateSession(want);
  }

  private updateSession(want: Want): void {
    const token = want.parameters?.['usbToken'];
    const port = want.parameters?.['usbPort'];
    if (typeof token === 'string' && /^[A-Za-z0-9_-]{32}$/.test(token) &&
      typeof port === 'number' && Number.isInteger(port) && port >= 1024 && port <= 65535) {
      AppStorage.setOrCreate('usbSession', 'http://127.0.0.1:' + port + '/' + token + '/');
      return;
    }
    const pairing = want.parameters?.['pairing'];
    if (typeof pairing === 'string') {
      AppStorage.setOrCreate('initialLanPairing', pairing);
    }
  }

  onWindowStageCreate(stage: window.WindowStage): void {
    stage.loadContent('pages/Index');
    stage.getMainWindow().then((mainWindow: window.Window) => {
      mainWindow.setWindowKeepScreenOn(true).catch(() => {});
    }).catch(() => {});
  }
}
