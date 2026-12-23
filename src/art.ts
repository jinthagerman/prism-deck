/** Library artwork: a blocky landscape, with colours picked from the name so tiles are easy to tell apart. */
export function drawArt(title: string, width: number, height: number, seedText = title): string {
  let seed = 7;
  for (const ch of seedText) seed = (seed * 31 + ch.codePointAt(0)!) >>> 0;
  const hue = seed % 360;
  const random = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 2 ** 32);

  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const g = canvas.getContext("2d")!;
  const sky = g.createLinearGradient(0, 0, 0, height);
  sky.addColorStop(0, `hsl(${hue} 55% 28%)`);
  sky.addColorStop(1, `hsl(${(hue + 40) % 360} 60% 62%)`);
  g.fillStyle = sky;
  g.fillRect(0, 0, width, height);

  const size = Math.round(Math.min(width, height) / 12);
  let top = Math.round((height * 0.68) / size);
  for (let x = 0; x * size < width; x++) {
    top += Math.floor(random() * 3) - 1;
    top = Math.max(Math.round((height * 0.58) / size), Math.min(top, Math.round((height * 0.8) / size)));
    for (let y = top; y * size < height; y++) {
      const light = (y === top ? 42 : y < top + 3 ? 27 : 20) + random() * 6;
      g.fillStyle = y === top ? `hsl(110 45% ${light}%)` : `hsl(${y < top + 3 ? 25 : 220} ${y < top + 3 ? 40 : 6}% ${light}%)`;
      g.fillRect(x * size, y * size, size, size);
    }
  }

  if (title) {
    let font = Math.round(height * (width > height ? 0.2 : 0.11));
    const setFont = () => (g.font = `800 ${font}px "Motiva Sans", sans-serif`);
    const wrap = () => {
      const lines: string[] = [];
      for (const word of title.split(/\s+/)) {
        const joined = lines.length ? `${lines[lines.length - 1]} ${word}` : word;
        if (lines.length && g.measureText(joined).width <= width * 0.86) lines[lines.length - 1] = joined;
        else lines.push(word);
      }
      return lines;
    };
    setFont();
    let lines = wrap();
    while (font > 24 && (lines.length > 3 || lines.some((l) => g.measureText(l).width > width * 0.86))) {
      font -= 4;
      setFont();
      lines = wrap();
    }
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillStyle = "#fff";
    g.shadowColor = "rgba(0,0,0,.6)";
    g.shadowBlur = font / 4;
    lines.forEach((line, i) =>
      g.fillText(line, width / 2, height * 0.32 + (i - (lines.length - 1) / 2) * font * 1.15),
    );
  }
  return canvas.toDataURL("image/png").split(",")[1];
}
