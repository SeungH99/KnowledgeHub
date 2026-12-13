// 편집기 자동 저장 규칙(화면정의서 DR39, 이슈 17의 잠정 값): 마지막 입력 2초 뒤에 보내고, 입력이 멈추지 않아도 처음 보내지 못한 변경부터 10초 안에는 보낸다.
// 요청은 한 번에 하나이고 날아가는 동안의 변경은 최신 내용 하나로 합친다. 실패하면 스스로 되풀이하지 않고 다음 입력이나 다시 시도에서 다시 보낸다.

export const AUTOSAVE_IDLE_MS = 2000;
export const AUTOSAVE_MAX_MS = 10_000;

export type AutosaveState = { kind: "saving" } | { kind: "saved"; at: Date } | { kind: "failed"; error: unknown };

export type AutosaverOptions = {
  /** 내용을 서버에 보낸다. keepalive는 페이지를 떠나는 중의 마지막 시도다. 실패하면 던진다. */
  send: (content: string, options: { keepalive: boolean }) => Promise<void>;
  onState: (state: AutosaveState) => void;
  /** 서버가 이미 가진 내용. 이것과 같아지면 보낼 것이 없다. */
  baseline: string;
};

export class Autosaver {
  private readonly send: AutosaverOptions["send"];
  private readonly onState: AutosaverOptions["onState"];
  private latest: string;
  private saved: string;
  private lastEditAt = 0;
  private dirtySince = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private inFlight: Promise<boolean> | null = null;
  private stopped = false;
  /** 보낸 요청이 실패했다. 그 요청이 서버에 닿았을 수도 있어 서버 내용을 모른다: 글자가 이전 저장본으로 돌아가도 다시 보내야 한다. */
  private uncertain = false;

  constructor(options: AutosaverOptions) {
    this.send = options.send;
    this.onState = options.onState;
    this.latest = options.baseline;
    this.saved = options.baseline;
  }

  /** 보내지 못한 변경이 있는가(날아가는 중인 것도 포함). */
  hasUnsaved(): boolean {
    return this.uncertain || this.latest !== this.saved;
  }

  change(content: string): void {
    if (this.stopped) return;
    const now = Date.now();
    if (!this.hasUnsaved()) this.dirtySince = now;
    this.latest = content;
    this.lastEditAt = now;
    this.schedule();
  }

  /** 서버가 이 내용을 갖게 됐음을 알린다(다시 연 임시 저장, 새 버전 저장 뒤). 보낼 변경이 없는 상태로 돌아간다. */
  reset(content: string): void {
    this.cancelTimer();
    this.latest = content;
    this.saved = content;
    this.uncertain = false;
  }

  /** 지금 보내고 끝나기를 기다린다. 날아가는 요청이 있으면 그 뒤 새 변경까지 보낸다. 모두 저장됐으면 true. */
  async flush(): Promise<boolean> {
    if (this.stopped) return false;
    this.cancelTimer();
    for (let round = 0; round < 20; round += 1) {
      if (this.inFlight) {
        const ok = await this.inFlight;
        if (!ok) return false;
        continue;
      }
      if (!this.hasUnsaved()) return true;
      const ok = await this.start(false);
      if (!ok) return false;
    }
    return !this.hasUnsaved();
  }

  /** 실패 뒤 [다시 시도]. flush와 같다. */
  retry(): Promise<boolean> {
    return this.flush();
  }

  /** 페이지를 떠나는 중의 마지막 시도(keepalive). 기다리지 않는다. */
  flushOnHide(): void {
    if (this.stopped || this.inFlight || !this.hasUnsaved()) return;
    this.cancelTimer();
    void this.start(true);
  }

  /**
   * 화면을 떠날 때: 보내지 못한 변경이 있으면 keepalive로 한 번 보내고 멈춘다. 날아가는 요청이 있으면 그것이 끝난 뒤 보낸다
   * (화면이 사라진 뒤에도 이 객체는 그 한 번을 마친다).
   */
  finish(): void {
    if (this.stopped) return;
    this.cancelTimer();
    const last = () => {
      if (this.stopped) return;
      if (this.hasUnsaved()) void this.start(true).then(() => this.stop());
      else this.stop();
    };
    if (this.inFlight) void this.inFlight.then(last);
    else last();
  }

  /** 편집 잠금을 잃었을 때. 이후 입력은 보내지 않는다(보내지 못한 글자는 hasUnsaved()로 남는다). */
  stop(): void {
    this.stopped = true;
    this.cancelTimer();
  }

  private cancelTimer(): void {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
  }

  private schedule(): void {
    this.cancelTimer();
    if (this.inFlight || !this.hasUnsaved()) return;
    const due = Math.min(this.lastEditAt + AUTOSAVE_IDLE_MS, this.dirtySince + AUTOSAVE_MAX_MS);
    this.timer = setTimeout(() => {
      this.timer = null;
      // 한 번에 요청 하나: 날아가는 요청이 있으면 그 성공 처리가 다시 건다. 보낼 것이 없으면(flush가 이미 보냈다) 아무것도 안 한다.
      if (this.stopped || this.inFlight || !this.hasUnsaved()) return;
      void this.start(false);
    }, Math.max(0, due - Date.now()));
  }

  private start(keepalive: boolean): Promise<boolean> {
    // 직접 보내는 길(flush, 떠나기)은 걸려 있던 타이머를 거둔다. 남기면 이 요청이 도는 동안 타이머가 또 보낸다.
    this.cancelTimer();
    const content = this.latest;
    this.onState({ kind: "saving" });
    const request = this.send(content, { keepalive }).then(
      () => {
        this.saved = content;
        this.uncertain = false;
        this.inFlight = null;
        if (!this.stopped) {
          this.onState({ kind: "saved", at: new Date() });
          // 날아가는 동안 더 입력했으면 그 내용은 새 변경으로 센다.
          if (this.hasUnsaved()) {
            this.dirtySince = this.lastEditAt;
            this.schedule();
          }
        }
        return true;
      },
      (error: unknown) => {
        this.inFlight = null;
        this.uncertain = true;
        this.dirtySince = Date.now();
        if (!this.stopped) this.onState({ kind: "failed", error });
        return false;
      },
    );
    this.inFlight = request;
    return request;
  }
}
