// 20 ms windows at the studio's 24 kHz. Input zero is the browser's
// echo-cancelled microphone, input one is the gain-adjusted speaker reference.
// Output buffers stay silent. Microphone samples never feed back into playback.
class Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.pcm = new Int16Array(480);
    this.band = new Float32Array(120);
    this.reference = new Float32Array(4096);
    this.cursor = this.i = this.referenceLife = 0;
    this.hp = this.prev = this.refHp = this.refPrev = 0;
    this.energy = this.crossings = this.bandSum = this.refSum = 0;
  }
  matchesSpeaker() {
    // Browser AEC is primary. Also reject residual copies at delays up to
    // 340 ms, including the acoustic tail after a source stops.
    const ref = this.reference, mic = this.band;
    let inputEnergy = 0;
    for (let i = 0; i < mic.length; i++) inputEnergy += mic[i] ** 2;
    if (inputEnergy < .00015) return false;
    for (let delay = 0; delay <= 2040; delay++) {
      let cross = 0, outputEnergy = 0;
      const start = this.cursor - mic.length - delay;
      for (let i = 0; i < mic.length; i++) {
        const x = ref[(start+i) & 4095];
        cross += x * mic[i];
        outputEnergy += x * x;
      }
      if (outputEnergy > .0004 && cross * cross > .38 * inputEnergy * outputEnergy) return true;
    }
    return false;
  }
  voiced() {
    // Require a speech-like pitch component, not just a loud click.
    const x = this.band;
    if (this.crossings < 2 || this.crossings > 154) return false;
    for (let k = 13; k <= 78; k++) {
      let a = 0, b = 0, ab = 0;
      for (let j = k; j < x.length; j++) {
        a += x[j] * x[j];
        b += x[j-k] * x[j-k];
        ab += x[j] * x[j-k];
      }
      if (ab > 0 && a > .00005 && b > .00005 && ab * ab > .22 * a * b) return true;
    }
    return false;
  }
  process(inputs) {
    const channel = inputs[0]?.[0], speaker = inputs[1]?.[0];
    if (!channel) return true;
    for (let j = 0; j < channel.length; j++) {
      const x = channel[j], y = speaker?.[j] || 0;
      const old = this.hp;
      this.hp = .965 * (this.hp + x - this.prev);
      this.refHp = .965 * (this.refHp + y - this.refPrev);
      this.prev = x;
      this.refPrev = y;
      if ((old >= 0) !== (this.hp >= 0)) this.crossings++;
      if (Math.abs(y) > .005) this.referenceLife = 19;
      this.energy += this.hp * this.hp;
      this.bandSum += this.hp;
      this.refSum += this.refHp;
      this.pcm[this.i++] = Math.max(-32768, Math.min(32767, Math.round(x * 32768)));
      if (!(this.i % 4)) {
        this.band[this.i / 4 - 1] = this.bandSum / 4;
        this.reference[this.cursor++ & 4095] = this.refSum / 4;
        this.bandSum = this.refSum = 0;
      }
      if (this.i === this.pcm.length) {
        const rms = Math.sqrt(this.energy / this.i);
        const echo = this.referenceLife > 0 && rms > .002 && this.matchesSpeaker();
        const voiced = !echo && rms > .0014 && this.voiced();
        this.port.postMessage({pcm: this.pcm, rms, echo, voiced}, [this.pcm.buffer]);
        this.pcm = new Int16Array(480);
        this.i = this.energy = this.crossings = 0;
        if (this.referenceLife > 0) this.referenceLife--;
      }
    }
    return true;
  }
}
registerProcessor('mic-capture', Capture);
