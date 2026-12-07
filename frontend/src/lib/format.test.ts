import { describe, expect, it } from 'vitest';
import type { AgentStep } from '../api/types';
import { textToHtml } from './emailHtml';
import { confidenceTone, humanize, mergeStep, priceError, relativeTime } from './format';

const step = (id: number, action = 'a'): AgentStep =>
  ({
    id,
    action,
    node: 'n',
    status: 'done',
    actor: 'agent',
    source_ref: 's',
    reasoning: 'r',
    evidence: [],
  }) as unknown as AgentStep;

describe('format helpers', () => {
  it('humanizes snake case', () => {
    expect(humanize('route_plan_approval')).toBe('Route plan approval');
  });

  it('flags confidence below the threshold', () => {
    expect(confidenceTone(0.8, 0.85)).toBe('low');
    expect(confidenceTone(0.9, 0.85)).toBe('ok');
    expect(confidenceTone(null, 0.85)).toBe('none');
  });

  it('merges live steps by id and caps the list', () => {
    const list = [step(1), step(2)];
    expect(mergeStep(list, step(2, 'b')).map((s) => s.action)).toEqual(['a', 'b']);
    expect(mergeStep(list, step(3)).length).toBe(3);
    expect(mergeStep(list, step(3), 2).map((s) => s.id)).toEqual([2, 3]);
  });

  it('formats relative times', () => {
    const now = new Date('2026-12-05T12:00:00Z');
    expect(relativeTime('2026-12-05T11:59:30Z', now)).toBe('30s ago');
    expect(relativeTime('2026-12-03T12:00:00Z', now)).toBe('2d ago');
  });
});

describe('priceError', () => {
  it('accepts positive prices and treats empty as not entered yet', () => {
    expect(priceError('1240')).toBeNull();
    expect(priceError('0.5')).toBeNull();
    expect(priceError('')).toBeNull();
    expect(priceError(undefined)).toBeNull();
  });
  it('rejects zero, negative and non-numeric prices', () => {
    expect(priceError('0')).toMatch(/greater than 0/);
    expect(priceError('-10')).toMatch(/greater than 0/);
    expect(priceError('abc')).toBe('Not a number');
  });
});

describe('textToHtml', () => {
  it('escapes markup and keeps paragraphs and line breaks', () => {
    expect(textToHtml('Hi <b>\n\nLine 1\nLine 2')).toBe('<p>Hi &lt;b&gt;</p><p>Line 1<br>Line 2</p>');
  });
});
