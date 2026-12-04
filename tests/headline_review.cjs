// Fixed equity-direction labels. Run with node tests/headline_review.cjs [path-to-grades.js].
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const grade = vm.runInNewContext(fs.readFileSync(process.argv[2] || path.join(__dirname, '../web/grades.js'), 'utf8') + '\nheadlineGrade');
const cases = [
  ['Oracle, CoreWeave and other tech stocks bounce back after selloff', 1],
  ['Futures point to Black Friday gains on Wall Street as global markets welcome U.S. resilience', 1],
  ['The tech rout should bottom soon, with a 25% rally for the S&P 500 to follow, says Deutsche Bank', 0],
  ['Is the stock market open for Thanksgiving? The answer might surprise you.', 0],
  ["Minutes of the Board's discount rate meetings on October 19 and October 28, 2026", 0],
  ['Federal Reserve announces College Fed Challenge winners', 0],
  ['Japanese Leading Indicator Change Rev. Actual -1.5 (Forecast -, Previous -1.6)', 0],
  ["BoE's Mann: Energy futures have not been a good guide to prices", 0],
  // Controlled challenges supplement published headlines.
  ['Treasury yields surge after the auction', 0],
  ['The Nasdaq hasn’t rallied since the announcement', 0],
  ['Stocks plunge on weaker earnings', -1],
  ['Shares rebound as sales beat estimates', 1]
];
const failures = cases.filter(([title,expected]) => Math.sign(grade(title).level) !== expected);
console.log(JSON.stringify({cases: cases.length, failures: failures.map(([title]) => title)}));
process.exitCode = failures.length ? 1 : 0;
