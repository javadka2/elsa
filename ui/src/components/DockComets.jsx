import { useEffect, useRef } from 'react';

/* Blue comets + faint twinkling stars drawn only in the empty chassis area around the
   three panels (the panels' rectangles are clipped out). Comets travel down-left with
   the tail pointing up-right, like the reference image. */
const ANGLE = (30 * Math.PI) / 180;
const DIR = { x: -Math.cos(ANGLE), y: Math.sin(ANGLE) };
const COMET_COUNT = 9;
const rand = (a, b) => a + Math.random() * (b - a);

function makeComet(w, h, wait) {
  const fromTop = Math.random() < 0.55;
  return {
    x: fromTop ? rand(w * 0.25, w + 80) : w + 60,
    y: fromTop ? -40 : rand(-40, h * 0.6),
    length: rand(120, 260),
    speed: rand(240, 440),
    width: rand(2.2, 3.8),
    wait,
  };
}

export default function DockComets() {
  const ref = useRef(null);

  useEffect(() => {
    const canvas = ref.current;
    const dock = canvas?.parentElement;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !dock || !ctx) return undefined;

    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const stars = Array.from({ length: 60 }, () => ({ x: Math.random(), y: Math.random(), r: rand(0.5, 1.3), s: rand(0.8, 2.2), p: rand(0, 6.3) }));
    let w = 0;
    let h = 0;
    let panels = [];
    let comets = [];
    let raf = 0;
    let last = 0;

    const measure = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const box = canvas.getBoundingClientRect();
      w = box.width;
      h = box.height;
      canvas.width = Math.max(1, Math.round(w * dpr));
      canvas.height = Math.max(1, Math.round(h * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      panels = [...dock.children]
        .filter((el) => el.classList.contains('hud-panel'))
        .map((el) => {
          const b = el.getBoundingClientRect();
          return { x: b.left - box.left, y: b.top - box.top, w: b.width, h: b.height };
        });
      if (!comets.length) {
        comets = Array.from({ length: COMET_COUNT }, (_, i) => makeComet(w, h, reduceMotion ? 0 : i * rand(0.3, 1.0)));
        if (reduceMotion) comets.forEach((c) => { c.x = rand(w * 0.2, w); c.y = rand(0, h); });
      }
    };

    const drawComet = (c) => {
      const hx = c.x;
      const hy = c.y;
      const tx = hx - DIR.x * c.length;
      const ty = hy - DIR.y * c.length;
      const px = (-DIR.y * c.width) / 2;
      const py = (DIR.x * c.width) / 2;
      const g = ctx.createLinearGradient(hx, hy, tx, ty);
      g.addColorStop(0, 'rgba(225,250,255,1)');
      g.addColorStop(0.1, 'rgba(90,205,255,.95)');
      g.addColorStop(1, 'rgba(30,110,255,0)');
      ctx.shadowColor = 'rgba(60,170,255,.9)';
      ctx.shadowBlur = 10;
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.moveTo(hx + px, hy + py);
      ctx.lineTo(tx, ty);
      ctx.lineTo(hx - px, hy - py);
      ctx.closePath();
      ctx.fill();
      ctx.beginPath();
      ctx.arc(hx, hy, c.width * 0.9, 0, Math.PI * 2);
      ctx.fillStyle = 'rgba(235,252,255,1)';
      ctx.fill();
      ctx.shadowBlur = 0;
      const glow = ctx.createRadialGradient(hx, hy, 0, hx, hy, c.width * 5);
      glow.addColorStop(0, 'rgba(90,200,255,.55)');
      glow.addColorStop(1, 'rgba(90,200,255,0)');
      ctx.fillStyle = glow;
      ctx.beginPath();
      ctx.arc(hx, hy, c.width * 5, 0, Math.PI * 2);
      ctx.fill();
    };

    const draw = (t) => {
      ctx.clearRect(0, 0, w, h);
      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, w, h);
      panels.forEach((p) => ctx.roundRect(p.x, p.y, p.w, p.h, 10));
      ctx.clip('evenodd');
      ctx.globalCompositeOperation = 'lighter';
      stars.forEach((s) => {
        const a = 0.15 + 0.35 * (Math.sin(t * s.s + s.p) * 0.5 + 0.5);
        ctx.fillStyle = `rgba(190,225,255,${a})`;
        ctx.beginPath();
        ctx.arc(s.x * w, s.y * h, s.r, 0, Math.PI * 2);
        ctx.fill();
      });
      comets.forEach((c) => { if (c.wait <= 0) drawComet(c); });
      ctx.restore();
    };

    const frame = (now) => {
      const dt = Math.min(0.05, (now - (last || now)) / 1000);
      last = now;
      comets.forEach((c) => {
        if (c.wait > 0) { c.wait -= dt; return; }
        c.x += DIR.x * c.speed * dt;
        c.y += DIR.y * c.speed * dt;
        if (c.x < -60 || c.y > h + 60) Object.assign(c, makeComet(w, h, rand(0.4, 2.2)));
      });
      draw(now / 1000);
      raf = requestAnimationFrame(frame);
    };

    measure();
    const observer = new ResizeObserver(() => { measure(); if (reduceMotion) draw(0); });
    observer.observe(dock);
    if (reduceMotion) draw(0);
    else raf = requestAnimationFrame(frame);

    return () => {
      cancelAnimationFrame(raf);
      observer.disconnect();
    };
  }, []);

  return <canvas ref={ref} className="dock-comets" aria-hidden="true" />;
}
