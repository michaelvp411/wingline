// SPDX-License-Identifier: AGPL-3.0-or-later
//! Pure signal helpers: downmix, resample to 16 kHz, cut into fixed frames.

/// Backend audio format (contract: `providers.SAMPLE_RATE`).
pub const SAMPLE_RATE: u32 = 16_000;
/// 50 ms per WebSocket frame (contract allows 20-100 ms).
pub const FRAME_SAMPLES: usize = 800;

/// Average interleaved channels into mono.
pub fn downmix(interleaved: &[f32], channels: usize) -> Vec<f32> {
    if channels <= 1 {
        return interleaved.to_vec();
    }
    interleaved
        .chunks_exact(channels)
        .map(|f| f.iter().sum::<f32>() / channels as f32)
        .collect()
}

/// Streaming resampler: a moving-average prefilter (crude anti-alias when
/// downsampling) followed by linear interpolation. Output positions are exact
/// integer ratios and state carries across calls, so chunked input gives the
/// same output as one big buffer.
// ponytail: boxcar + linear is fine for speech-to-STT; swap in a windowed-sinc
// (e.g. rubato) if WER on system audio is worse than on mic audio at the M3 gate.
pub struct Resampler {
    in_rate: u64,
    out_rate: u64,
    next_out: u64, // index of the next output sample
    consumed: u64, // input samples seen so far
    prev: f32,     // input sample `consumed - 1`
    taps: Vec<f32>,
    tap_pos: usize,
    tap_sum: f32,
}

impl Resampler {
    pub fn new(in_rate: u32, out_rate: u32) -> Self {
        let k = (in_rate / out_rate).max(1) as usize;
        Self {
            in_rate: in_rate as u64,
            out_rate: out_rate as u64,
            next_out: 0,
            consumed: 0,
            prev: 0.0,
            taps: vec![0.0; k],
            tap_pos: 0,
            tap_sum: 0.0,
        }
    }

    pub fn process(&mut self, input: &[f32], out: &mut Vec<f32>) {
        if input.is_empty() {
            return;
        }
        let k = self.taps.len();
        let x: Vec<f32> = input
            .iter()
            .map(|&s| {
                self.tap_sum += s - self.taps[self.tap_pos];
                self.taps[self.tap_pos] = s;
                self.tap_pos = (self.tap_pos + 1) % k;
                if self.tap_pos == 0 {
                    self.tap_sum = self.taps.iter().sum(); // stop f32 drift on long calls
                }
                self.tap_sum / k as f32
            })
            .collect();
        let end = self.consumed + x.len() as u64;
        let at = |j: u64| {
            if j < self.consumed {
                self.prev
            } else {
                x[(j - self.consumed) as usize]
            }
        };
        loop {
            let pos = self.next_out * self.in_rate;
            let i = pos / self.out_rate;
            if i + 1 >= end {
                break;
            }
            let frac = (pos % self.out_rate) as f32 / self.out_rate as f32;
            let (a, b) = (at(i), at(i + 1));
            out.push(a + (b - a) * frac);
            self.next_out += 1;
        }
        self.consumed = end;
        self.prev = *x.last().unwrap();
    }
}

/// Collects 16 kHz mono samples and yields full `FRAME_SAMPLES` frames.
#[derive(Default)]
pub struct Framer {
    buf: Vec<f32>,
}

impl Framer {
    pub fn push(&mut self, samples: &[f32]) -> Vec<Vec<f32>> {
        self.buf.extend_from_slice(samples);
        let (chunks, _) = self.buf.as_chunks::<FRAME_SAMPLES>();
        let frames: Vec<Vec<f32>> = chunks.iter().map(|c| c.to_vec()).collect();
        self.buf.drain(..frames.len() * FRAME_SAMPLES);
        frames
    }
}

/// f32 [-1, 1] to s16le bytes.
pub fn to_s16le(samples: &[f32]) -> Vec<u8> {
    samples
        .iter()
        .flat_map(|&s| ((s.clamp(-1.0, 1.0) * i16::MAX as f32) as i16).to_le_bytes())
        .collect()
}

/// Root mean square, 0..1 for the level meter.
pub fn rms(samples: &[f32]) -> f32 {
    if samples.is_empty() {
        return 0.0;
    }
    (samples.iter().map(|s| s * s).sum::<f32>() / samples.len() as f32)
        .sqrt()
        .min(1.0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f32::consts::PI;

    fn sine(freq: f32, rate: u32, n: usize) -> Vec<f32> {
        (0..n)
            .map(|i| (2.0 * PI * freq * i as f32 / rate as f32).sin() * 0.5)
            .collect()
    }

    fn resample_all(input: &[f32], in_rate: u32, chunk: usize) -> Vec<f32> {
        let mut r = Resampler::new(in_rate, SAMPLE_RATE);
        let mut out = Vec::new();
        for c in input.chunks(chunk) {
            r.process(c, &mut out);
        }
        out
    }

    #[test]
    fn output_length_matches_rate_ratio() {
        for rate in [48_000, 44_100, 32_000, 16_000, 8_000] {
            let out = resample_all(&vec![0.0; rate as usize], rate, 480);
            assert!(
                (out.len() as i64 - 16_000).abs() <= 2, // output lags by one input sample
                "{rate}: {}",
                out.len()
            );
        }
    }

    #[test]
    fn chunking_does_not_change_output() {
        let input = sine(440.0, 44_100, 44_100);
        let whole = resample_all(&input, 44_100, input.len());
        let chunked = resample_all(&input, 44_100, 441);
        assert_eq!(whole, chunked);
    }

    #[test]
    fn preserves_tone_frequency() {
        // 1 s of 440 Hz at 48 kHz -> 16 kHz: ~880 sign changes either way.
        let out = resample_all(&sine(440.0, 48_000, 48_000), 48_000, 480);
        let crossings = out
            .windows(2)
            .filter(|w| (w[0] < 0.0) != (w[1] < 0.0))
            .count();
        assert!((878..=882).contains(&crossings), "{crossings}");
        // Amplitude survives the 3-tap prefilter at speech frequencies.
        assert!(rms(&out[1600..]) > 0.33, "{}", rms(&out[1600..]));
    }

    #[test]
    fn constant_signal_stays_constant() {
        let out = resample_all(&vec![0.25; 4_800], 48_000, 100);
        assert!(out[16..].iter().all(|s| (s - 0.25).abs() < 1e-6));
    }

    #[test]
    fn downmix_averages_channels() {
        assert_eq!(downmix(&[1.0, 0.0, 0.5, 0.5], 2), vec![0.5, 0.5]);
        assert_eq!(downmix(&[0.1, 0.2], 1), vec![0.1, 0.2]);
    }

    #[test]
    fn framer_emits_full_frames_and_keeps_remainder() {
        let mut f = Framer::default();
        assert!(f.push(&[0.0; 500]).is_empty());
        let frames = f.push(&[0.0; 1_200]);
        assert_eq!(frames.len(), 2);
        assert!(frames.iter().all(|fr| fr.len() == FRAME_SAMPLES));
        assert_eq!(f.push(&[0.0; 700]).len(), 1); // 100 left over + 700
        assert_eq!(FRAME_SAMPLES * 1000 / SAMPLE_RATE as usize, 50); // 50 ms
    }

    #[test]
    fn s16le_encoding_and_clamping() {
        assert_eq!(to_s16le(&[0.0, 1.0, -2.0]), [0, 0, 0xff, 0x7f, 0x01, 0x80]);
    }

    #[test]
    fn rms_of_full_scale_square_is_one() {
        assert_eq!(rms(&[1.0, -1.0, 1.0]), 1.0);
        assert_eq!(rms(&[]), 0.0);
    }
}
