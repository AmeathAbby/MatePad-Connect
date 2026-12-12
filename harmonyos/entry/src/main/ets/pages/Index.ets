import { webview } from '@kit.ArkWeb';
import { cryptoFramework } from '@kit.CryptoArchitectureKit';
import { inputMethod } from '@kit.IMEKit';
import { window } from '@kit.ArkUI';

class KeyboardBridge {
  private callback: (focus: string) => void;
  private disconnect: () => void;

  constructor(callback: (focus: string) => void, disconnect: () => void) {
    this.callback = callback;
    this.disconnect = disconnect;
  }

  open(focus: string): void {
    this.callback(focus);
  }

  close(): void {
    this.disconnect();
  }
}

function digest(bytes: Uint8Array): string {
  const md = cryptoFramework.createMd('SHA256');
  md.updateSync({ data: bytes });
  const output = md.digestSync().data;
  let hex = '';
  for (let i = 0; i < output.length; i++) {
    hex += output[i].toString(16).padStart(2, '0');
  }
  return hex;
}

function isLan(host: string): boolean {
  const parts = host.split('.');
  if (parts.length !== 4) {
    return false;
  }
  const numbers = parts.map((part: string) => Number(part));
  if (numbers.some((number: number) => !Number.isInteger(number) || number < 0 || number > 255)) {
    return false;
  }
  const a = numbers[0];
  const b = numbers[1];
  return a === 10 || a === 192 && b === 168 || a === 172 && b >= 16 && b <= 31 ||
    a === 169 && b === 254;
}

@Entry
@Component
struct Index {
  @StorageLink('initialLanPairing') initialPairing: string = '';
  @StorageLink('usbSession') @Watch('usbChanged') usbSession: string = '';
  @State mode: string = 'home';
  @State pairing: string = '';
  @State status: string = '';
  @State origin: string = '';
  @State connecting: boolean = false;
  @State keyboardVisible: boolean = false;
  @State draft: string = '';
  private focusTag: string = '';
  private fingerprint: string = '';
  private secret: string = '';
  private trusted: boolean = false;
  private controller: webview.WebviewController = new webview.WebviewController();
  private usbController: webview.WebviewController = new webview.WebviewController();
  private usbAttached: boolean = false;
  private bridge: KeyboardBridge = new KeyboardBridge((focus: string) => this.openKeyboard(focus),
    () => this.disconnect());

  private async fullscreen(enabled: boolean): Promise<void> {
    const context = this.getUIContext().getHostContext();
    if (context) {
      const current = await window.getLastWindow(context);
      if (enabled === (this.origin.length > 0 || this.mode === 'usb' && this.usbSession.length > 0)) {
        await current.setWindowLayoutFullScreen(enabled);
        await current.setWindowSystemBarEnable(enabled ? [] : ['status', 'navigation']);
      }
    }
  }

  aboutToAppear(): void {
    if (this.usbSession.length > 0) {
      this.usbChanged();
      return;
    }
    if (this.initialPairing.length > 0) {
      this.mode = 'lan';
      this.pairing = this.initialPairing;
      this.initialPairing = '';
      this.connect();
    }
  }

  private usbChanged(): void {
    if (!this.usbSession.length) {
      return;
    }
    if (this.origin.length > 0) {
      this.disconnect();
    }
    this.mode = 'usb';
    if (this.usbAttached) {
      this.usbController.loadUrl(this.usbSession);
    }
    this.fullscreen(true).catch(() => {});
  }

  private goHome(): void {
    this.mode = 'home';
    this.usbAttached = false;
    this.usbSession = '';
    this.usbController = new webview.WebviewController();
    this.disconnect();
  }

  private connect(): void {
    const match = /^([0-9.]+):([0-9]{1,5})#([a-fA-F0-9]{64})#([A-Za-z0-9_-]{24})$/.exec(this.pairing.trim());
    if (!match || !isLan(match[1]) || Number(match[2]) < 1024 || Number(match[2]) > 65535) {
      this.status = '请粘贴 Windows 端显示的完整配对串。';
      return;
    }
    this.fingerprint = match[3].toLowerCase();
    this.secret = match[4];
    this.trusted = false;
    this.status = '';
    this.connecting = true;
    this.origin = 'https://' + match[1] + ':' + match[2];
    this.fullscreen(true).catch(() => {});
    const requestedOrigin = this.origin;
    setTimeout(() => {
      if (requestedOrigin === this.origin && this.connecting) {
        this.status = '连接超时。请检查电脑服务、局域网和 Windows 防火墙。';
        this.disconnect();
      }
    }, 10000);
  }

  private async loaded(url: string): Promise<void> {
    const origin = this.origin;
    if (!origin || (url !== origin && url !== origin + '/')) {
      return;
    }
    try {
      const chain = await this.controller.getCertificate();
      if (origin !== this.origin) {
        return;
      }
      if (!chain.length || digest((await chain[0].getEncoded()).data) !== this.fingerprint) {
        this.status = '证书指纹不匹配，请重新复制电脑上的配对串。';
        this.disconnect();
        return;
      }
      this.trusted = true;
      await this.controller.runJavaScript('window.startSession(' + JSON.stringify(this.secret) + ')');
      this.connecting = false;
    } catch (error) {
      this.status = '无法核验证书或加载远程桌面。';
      this.disconnect();
    }
  }

  private disconnect(): void {
    if (this.trusted) {
      this.controller.runJavaScript('window.disconnect()').catch(() => {});
    }
    this.trusted = false;
    this.connecting = false;
    this.keyboardVisible = false;
    this.secret = '';
    this.origin = '';
    this.controller = new webview.WebviewController();
    this.fullscreen(false).catch(() => {});
  }

  private openKeyboard(focus: string): void {
    if (!this.trusted || !/^[0-9]{0,10}$/.test(focus)) {
      return;
    }
    this.focusTag = focus;
    this.keyboardVisible = true;
    setTimeout(() => {
      if (this.keyboardVisible) {
        try {
          this.getUIContext().getFocusController().requestFocus('lan-native-keyboard');
          inputMethod.getController().showTextInput().catch(() => {});
        } catch (error) {
          // A direct tap on the native input stays available.
        }
      }
    }, 120);
  }

  private submit(): void {
    if (!this.trusted || !this.draft.length) {
      return;
    }
    const text = this.draft;
    this.draft = '';
    this.controller.runJavaScript('window.commitText(' + JSON.stringify(text) + ',' +
      JSON.stringify(this.focusTag) + ')').catch(() => {});
  }

  build() {
    Column() {
      if (this.mode === 'home') {
        Column({ space: 16 }) {
          Text('MatePad Connect').fontSize(32).fontWeight(FontWeight.Medium).fontColor('#EAF1FF')
          Button('USB 有线扩展屏').width('100%').height(54).onClick(() => { this.mode = 'usb'; })
          Button('局域网远程控制').width('100%').height(54).onClick(() => { this.mode = 'lan'; })
        }.width('64%').constraintSize({ maxWidth: 450 }).layoutWeight(1).justifyContent(FlexAlign.Center)
      } else if (this.mode === 'usb') {
        if (this.usbSession.length > 0) {
          Stack({ alignContent: Alignment.TopEnd }) {
            Web({ src: this.usbSession, controller: this.usbController, incognitoMode: true })
              .width('100%').height('100%')
              .javaScriptAccess(true).fileAccess(false).domStorageAccess(false)
              .onControllerAttached(() => {
                this.usbAttached = true;
              })
              .onLoadIntercept((event) => !event || !event.data.getRequestUrl().startsWith(this.usbSession))
            Button('返回主页').fontSize(12).height(32).opacity(0.8)
              .margin({ top: 10, right: 14 }).onClick(() => this.goHome())
          }.width('100%').layoutWeight(1)
        } else {
          Column({ space: 16 }) {
            Text('等待 Windows 扩展屏').fontSize(25).fontColor('#EAF1FF')
            Text('连接 USB 数据线，然后在 Windows 端点击「开始扩展」。').fontColor('#ABC0DE')
            Button('返回主页').onClick(() => this.goHome())
          }.layoutWeight(1).justifyContent(FlexAlign.Center)
        }
      } else if (this.origin.length > 0) {
        if (this.connecting) {
          Row() {
            Text('正在连接电脑…').fontSize(14).fontColor('#ABC0DE').layoutWeight(1)
            Button('取消').onClick(() => this.disconnect())
          }.padding(12)
        }
        Web({ src: this.origin + '/', controller: this.controller, incognitoMode: true })
          .layoutWeight(1)
          .width('100%')
          .fileAccess(false)
          .javaScriptAccess(true)
          .javaScriptProxy({ object: this.bridge, name: 'NativeKeyboard', methodList: ['open', 'close'],
            controller: this.controller })
          .onLoadIntercept((event) => !event || !this.matchesOrigin(event.data.getRequestUrl()))
          .onSslErrorEvent((event: SslErrorEvent) => {
            try {
              const chain = event.certChainData;
              if (this.matchesOrigin(event.url) && chain && chain.length > 0 &&
                digest(chain[0]) === this.fingerprint) {
                event.handler.handleConfirm();
                return;
              }
            } catch (error) {
              // Cancel any connection that cannot be verified.
            }
            event.handler.handleCancel();
          })
          .onPageEnd((event) => {
            if (event) {
              this.loaded(event.url).catch(() => {});
            }
          })
        if (this.keyboardVisible) {
          Row({ space: 8 }) {
            TextInput({ text: this.draft, placeholder: '用鸿蒙输入法输入，确认后发送' })
              .id('lan-native-keyboard')
              .layoutWeight(1)
              .backgroundColor('#EAF1FF')
              .fontColor('#172032')
              .placeholderColor('#4F5E75')
              .maxLength(500)
              .enterKeyType(EnterKeyType.Send)
              .onChange((value: string) => this.draft = value)
              .onSubmit(() => this.submit())
            Button('发送').onClick(() => this.submit())
            Button('收起').onClick(() => {
              this.keyboardVisible = false;
              inputMethod.getController().hideTextInput().catch(() => {});
            })
          }.padding({ left: 12, right: 12, bottom: 8, top: 6 })
        }
      } else {
        Column({ space: 16 }) {
          Text('MatePad 局域网远程控制').fontSize(26).fontWeight(FontWeight.Medium).fontColor('#EAF1FF')
          Text('在电脑上启动服务，再粘贴配对串。').fontSize(15).fontColor('#ABC0DE')
          TextInput({ text: this.pairing, placeholder: 'Windows 配对串' }).maxLength(128)
            .type(InputType.Password)
            .backgroundColor('#EAF1FF').fontColor('#172032').placeholderColor('#4F5E75')
            .onChange((value: string) => this.pairing = value)
          Button('连接电脑').onClick(() => this.connect())
          Button('返回主页').onClick(() => this.goHome())
          if (this.status.length > 0) {
            Text(this.status).fontColor('#F6B3A8')
          }
        }.width('70%').constraintSize({ maxWidth: 620 }).layoutWeight(1).justifyContent(FlexAlign.Center)
      }
    }.width('100%').height('100%').backgroundColor('#0B111D')
  }

  private matchesOrigin(url: string): boolean {
    return this.origin.length > 0 && (url === this.origin || url.startsWith(this.origin + '/'));
  }
}
