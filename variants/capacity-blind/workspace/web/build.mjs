// Build the React UI into web/dist (served by FastAPI at /).
// Run from web/:  npm run build
import esbuild from 'esbuild';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const dist = path.join(here, 'dist');
fs.mkdirSync(dist, { recursive: true });

await esbuild.build({
  entryPoints: [path.join(here, 'src', 'main.jsx')],
  bundle: true,
  format: 'iife',
  outfile: path.join(dist, 'app.js'),
  minify: true,
  sourcemap: false,
  jsx: 'automatic',
  loader: { '.js': 'jsx' },
  define: { 'process.env.NODE_ENV': '"production"' },
  target: ['chrome110', 'firefox110', 'safari16'],
  legalComments: 'none',
  logLevel: 'info',
});

fs.copyFileSync(path.join(here, 'index.html'), path.join(dist, 'index.html'));
console.log('Built web/dist (app.js, app.css, index.html)');
