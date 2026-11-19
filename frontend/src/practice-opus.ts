export const practiceOpus = "opus-v1";
const sources = 6;
const headerBytes = sources * 4;

export function supportsPracticeOpus() {
  return typeof OfflineAudioContext !== "undefined" &&
    Boolean(document.createElement("audio").canPlayType('audio/ogg; codecs="opus"'));
}

export async function decodePracticeOpus(decoder: OfflineAudioContext, bytes: ArrayBuffer,
  chunk: { frames: number; trim_start?: number; encoded_frames?: number }) {
  const { frames, trim_start: start, encoded_frames: length } = chunk;
  if (start == null || length == null || !Number.isInteger(start) || !Number.isInteger(length) ||
    start < 0 || start + frames > length || bytes.byteLength <= headerBytes) {
    throw new Error("Invalid compressed practice audio chunk");
  }
  const pcm = new Int16Array(frames * sources * 2);
  const sizes = new DataView(bytes);
  let offset = headerBytes;
  for (let source = 0; source < sources; source++) {
    const size = sizes.getUint32(source * 4, true);
    const end = offset + size;
    if (!size || end > bytes.byteLength) throw new Error("Invalid compressed practice audio stream");
    const decoded = await decoder.decodeAudioData(bytes.slice(offset, end));
    if (decoded.length !== length || decoded.sampleRate !== decoder.sampleRate || decoded.numberOfChannels !== 2) {
      throw new Error("Compressed practice audio did not match the reference timeline");
    }
    for (let channel = 0; channel < 2; channel++) {
      const samples = decoded.getChannelData(channel);
      for (let frame = 0, output = source * 2 + channel; frame < frames; frame++, output += sources * 2) {
        pcm[output] = Math.round(Math.max(-32768, Math.min(32767, samples[start + frame] * 32768)));
      }
    }
    offset = end;
  }
  if (offset !== bytes.byteLength) throw new Error("Unexpected data in compressed practice audio");
  return pcm.buffer;
}
