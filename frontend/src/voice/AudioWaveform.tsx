import { useRef, useEffect } from 'react';

interface AudioWaveformProps {
  stream: MediaStream | null;
  isActive: boolean;
}

export default function AudioWaveform({ stream, isActive }: AudioWaveformProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const animRef = useRef<number | null>(null);

  useEffect(() => {
    if (!stream || !isActive) return;
    const canvas = canvasRef.current;
    if (!canvas) return;

    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    const audioCtx = new AudioCtx();
    const source = audioCtx.createMediaStreamSource(stream);
    const analyser = audioCtx.createAnalyser();
    analyser.fftSize = 256;
    analyser.smoothingTimeConstant = 0.8;
    source.connect(analyser);

    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const bufferLength = analyser.frequencyBinCount;
    const dataArray = new Uint8Array(bufferLength);

    const draw = () => {
      const w = canvas.width;
      const h = canvas.height;
      analyser.getByteFrequencyData(dataArray);
      ctx.clearRect(0, 0, w, h);

      const barCount = 48;
      const gap = 3;
      const barWidth = (w - (barCount - 1) * gap) / barCount;
      const centerY = h / 2;

      for (let i = 0; i < barCount; i++) {
        const dataIndex = Math.floor((i / barCount) * bufferLength * 0.8) + 4;
        const value = dataArray[dataIndex] || 0;
        const barHeight = Math.max(3, (value / 255) * (h * 0.8));
        const x = i * (barWidth + gap);
        const halfBar = barHeight / 2;
        const hue = 240 - (value / 255) * 60;
        const saturation = 70 + (value / 255) * 30;
        const lightness = 55 + (value / 255) * 15;

        ctx.fillStyle = `hsla(${hue}, ${saturation}%, ${lightness}%, 0.85)`;
        ctx.beginPath();
        ctx.roundRect(x, centerY - halfBar, barWidth, barHeight, barWidth / 2);
        ctx.fill();
      }
      animRef.current = requestAnimationFrame(draw);
    };

    draw();
    return () => {
      if (animRef.current !== null) cancelAnimationFrame(animRef.current);
      void audioCtx.close();
    };
  }, [stream, isActive]);

  if (!isActive) return null;

  return (
    <div className="w-full flex items-center justify-center py-2" aria-label="Live microphone waveform">
      <div className="w-full max-w-md h-14 rounded-2xl bg-slate-900/70 border border-slate-700 p-2 overflow-hidden">
        <canvas ref={canvasRef} width={400} height={44} className="w-full h-full" />
      </div>
    </div>
  );
}
