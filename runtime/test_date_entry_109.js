const fs = require('fs');
const vm = require('vm');
const source = fs.readFileSync('ui/app.js', 'utf8');
const months = source.match(/const MONTHS=\{[^\n]+/);
const parser = source.match(/function parseDateInput\(value\)\{[\s\S]*?\n\}/);
if (!months || !parser) throw new Error('Date parser not found');
const context = {};
vm.runInNewContext(months[0] + '\n' + parser[0] + '\nthis.parseDateInput=parseDateInput;', context);
const cases = [
  ['2001-05-01', '2001-05-01'],
  ['01-May-2001', '2001-05-01'],
  ['01/05/2001', '2001-05-01'],
  ['٠١-٠٥-٢٠٠١', '2001-05-01'],
  ['31-Feb-2001', null],
  ['2026-13-01', null],
];
for (const [input, expected] of cases) {
  const actual = context.parseDateInput(input);
  if (actual !== expected) throw new Error(`${input}: expected ${expected}, got ${actual}`);
}
process.stdout.write('PASS: manual date parsing (ISO, DD-MMM-YYYY, DMY, Arabic digits, invalid dates)\n');
