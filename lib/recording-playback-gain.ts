// The playback endpoint redirects to private storage. Opaque media can play
// natively, but connecting it to Web Audio would silence it.
export async function canAmplifyRecording(url: string, signal: AbortSignal) {
  if (typeof AudioContext === 'undefined') return false;
  try {
    const response = await fetch(url, {
      signal: AbortSignal.any([signal, AbortSignal.timeout(3500)]),
      headers: { Range: 'bytes=0-0' },
      credentials: 'same-origin',
      mode: 'cors',
    });
    void response.body?.cancel().catch(() => {});
    return response.ok && !response.headers.get('content-type')?.includes('text/html');
  } catch {
    return false;
  }
}

export function attachRecordingGain(video: HTMLVideoElement, controls: HTMLElement, onUnavailable: () => void) {
  const listeners = new AbortController();
  const options = { capture: true, signal: listeners.signal };
  let context: AudioContext | undefined;
  let source: MediaElementAudioSourceNode | undefined;
  let gain: GainNode | undefined;

  async function activate() {
    try {
      context ??= new AudioContext();
      if (context.state !== 'running') await context.resume();
      if (listeners.signal.aborted || source) return;
      gain = context.createGain();
      gain.gain.value = 1.25;
      gain.connect(context.destination);
      source = context.createMediaElementSource(video);
      source.connect(gain);
    } catch {
      if (!listeners.signal.aborted) onUnavailable();
    }
  }

  controls.addEventListener('click', activate, options);
  controls.addEventListener('keydown', activate, options);
  video.addEventListener('play', activate, options);
  return () => {
    listeners.abort();
    source?.disconnect();
    gain?.disconnect();
    if (context && context.state !== 'closed') void context.close().catch(() => {});
  };
}
