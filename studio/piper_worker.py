"""One bounded synthesis batch; launched with the isolated Piper interpreter."""
import json
import sys
import wave
from piper import PiperVoice, SynthesisConfig


def main():
    request = json.load(sys.stdin)
    voice = PiperVoice.load(request['model'])
    # Short stage cues need a brisk, consistent delivery without extreme stretching.
    settings = SynthesisConfig(length_scale=0.82, noise_scale=0.5, noise_w_scale=0.333)
    counts = SynthesisConfig(length_scale=0.45, noise_scale=0.5, noise_w_scale=0.333)
    for item in request['items']:
        with wave.open(item['path'], 'wb') as output:
            voice.synthesize_wav(item['text'], output, syn_config=counts if item['text'] in
                                 ('one','two','three','four','five','six','seven','eight','nine','ten','eleven','twelve',
                                  '1','2','3','4','5','6','7','8','9','10','11','12') else settings)


if __name__ == '__main__':
    main()
