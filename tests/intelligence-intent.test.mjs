import fs from 'node:fs';
import assert from 'node:assert/strict';
import ts from 'typescript';

const source = fs.readFileSync(
  'src/server/_lib/intelligence.ts',
  'utf8'
);

const compiled = ts.transpile(source, {
  module: ts.ModuleKind.ESNext,
  target: ts.ScriptTarget.ES2022,
});

const moduleUrl = `data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`;
const { classifyUserIntent } = await import(moduleUrl);

const cases = [
  {
    name: 'lokasi toko',
    message: 'Di mana lokasi Toko AGM 2?',
    expected: 'showroom_info',
  },
  {
    name: 'jam operasional saja',
    message: 'Berapa jam operasional Toko AGM 2?',
    expected: 'operating_hours',
  },
  {
    name: 'jam dan lokasi sekaligus',
    message: 'Berapa jam operasional Toko AGM 2 dan di mana lokasinya?',
    expected: 'showroom_info',
  },
  {
    name: 'informasi pengiriman',
    message: 'Apakah Toko AGM 2 bisa kirim ke luar kota?',
    expected: 'shipping_policy',
  },
];

for (const test of cases) {
  const actual = classifyUserIntent(test.message);
  assert.equal(actual, test.expected, test.name);
  console.log(`PASS: ${test.name} -> ${actual}`);
}

const productLocationQuery =
  classifyUserIntent('Apakah lemari kaca tersedia dan di mana lokasinya?');

assert.notEqual(
  productLocationQuery,
  'showroom_info',
  'pertanyaan produk tidak boleh berubah menjadi intent lokasi toko'
);

console.log(
  `PASS: pertanyaan produk tetap bukan showroom_info -> ${productLocationQuery}`
);

console.log('\\nAll intent regression tests passed.');
