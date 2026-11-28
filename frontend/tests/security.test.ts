import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? files(path) : [path];
  });
}

describe('source hygiene', () => {
  it('never uses raw HTML sinks or dynamic code execution', () => {
    const banned = /dangerouslySetInnerHTML|\.innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function\(/;
    const offenders = files(join(__dirname, '..', 'src')).filter((file) => banned.test(readFileSync(file, 'utf8')));
    expect(offenders).toEqual([]);
  });

  it('only renders raw anchors with sanitised or same-origin hrefs', () => {
    const offenders = files(join(__dirname, '..', 'src'))
      .filter((file) => file.endsWith('.tsx'))
      .filter((file) => /<a\b[^>]*\bhref=\{(?!safe\b|exportUrl\()/.test(readFileSync(file, 'utf8')));
    expect(offenders).toEqual([]);
  });
});
