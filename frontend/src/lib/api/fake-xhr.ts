import { vi } from "vitest";

// 시험용 가짜 XMLHttpRequest. 업로드 진행률을 시험하려면 브라우저의 XHR 모양이 필요하다(fetch에는 업로드 진행 이벤트가 없다).
// 운영 코드에서는 쓰지 않는다.

export type XhrCall = { method: string; url: string; headers: Headers; body: Document | XMLHttpRequestBodyInit | null };
export type XhrControl = {
  /** 보낸 바이트가 total 중 loaded만큼 갔다고 알린다. */
  progress: (loaded: number, total: number) => void;
};
export type XhrAnswer = Response | "network";
export type XhrHandler = (call: XhrCall, control: XhrControl) => XhrAnswer | Promise<XhrAnswer>;

export class FakeXhr extends EventTarget {
  static handler: XhrHandler = () => new Response("{}", { status: 200 });
  static instances: FakeXhr[] = [];

  readonly upload = new EventTarget();
  status = 0;
  responseText = "";
  aborted = false;
  private method = "GET";
  private url = "";
  private readonly headers = new Headers();

  constructor() {
    super();
    FakeXhr.instances.push(this);
  }

  open(method: string, url: string) {
    this.method = method;
    this.url = url;
  }

  setRequestHeader(name: string, value: string) {
    this.headers.set(name, value);
  }

  send(body: Document | XMLHttpRequestBodyInit | null = null) {
    const control: XhrControl = {
      progress: (loaded, total) => {
        if (this.aborted) return;
        this.upload.dispatchEvent(new ProgressEvent("progress", { loaded, total, lengthComputable: true }));
      },
    };
    void Promise.resolve(FakeXhr.handler({ method: this.method, url: this.url, headers: this.headers, body }, control)).then(async (answer) => {
      if (this.aborted) return;
      if (answer === "network") {
        this.dispatchEvent(new Event("error"));
        return;
      }
      this.status = answer.status;
      this.responseText = await answer.text();
      this.dispatchEvent(new Event("load"));
    });
  }

  abort() {
    this.aborted = true;
    this.dispatchEvent(new Event("abort"));
  }
}

export function installFakeXhr(handler: XhrHandler) {
  FakeXhr.instances = [];
  FakeXhr.handler = handler;
  vi.stubGlobal("XMLHttpRequest", FakeXhr);
}
