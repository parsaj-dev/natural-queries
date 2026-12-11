import { describe, expect, it } from 'vitest';
import type { MultiChapterStory, Story, StoryStep } from '@/API/StoryModeAPI';
import { DATA_OPTIONS, DIFFICULTIES, pickSelection, SKILL_OPTIONS, toLesson } from './lessons';

const step = (task: string): StoryStep => ({
  context: 'c',
  task,
  hint: 'h',
  solution: 'SELECT 1',
  explanation: { overview: 'o', steps: [] },
});

describe('pickSelection', () => {
  const dataValues = DATA_OPTIONS.map((option) => option.value);
  const skillValues = SKILL_OPTIONS.map((option) => option.value);

  it('picks something valid at every level, whatever the dice say', () => {
    for (const { value } of DIFFICULTIES) {
      for (const roll of [0, 0.37, 0.999]) {
        const picked = pickSelection(value, () => roll);
        expect(picked.elements.length).toBeGreaterThan(0);
        expect(picked.skills.length).toBeGreaterThan(0);
        expect(new Set(picked.elements).size).toBe(picked.elements.length);
        expect(new Set(picked.skills).size).toBe(picked.skills.length);
        expect(picked.elements.every((item) => dataValues.includes(item))).toBe(true);
        expect(picked.skills.every((item) => skillValues.includes(item))).toBe(true);
      }
    }
  });

  it('always gives a beginner plain SELECT', () => {
    expect(pickSelection('beginner', () => 0.999).skills).toContain('basic_select');
  });
});

describe('toLesson', () => {
  it('treats a single lesson as one untitled chapter', () => {
    const story: Story = {
      title: 'T',
      context: 'About',
      difficulty: 'beginner',
      elements: [],
      skills: [],
      steps: [step('a'), step('b')],
    };
    const lesson = toLesson(story);
    expect(lesson.context).toBe('About');
    expect(lesson.chapters).toHaveLength(1);
    expect(lesson.chapters[0].title).toBeNull();
    expect(lesson.tasks.map((task) => task.key)).toEqual(['0-0', '0-1']);
  });

  it('numbers tasks across the chapters of a course', () => {
    const chapter = (title: string, tasks: string[]) => ({
      title,
      introduction: 'i',
      learning_objectives: ['x'],
      steps: tasks.map(step),
      conclusion: 'done',
    });
    const story: MultiChapterStory = {
      title: 'T',
      overall_context: 'Premise',
      difficulty: 'advanced',
      elements: [],
      skills: [],
      chapters: [chapter('One', ['a', 'b']), chapter('Two', ['c'])],
    };
    const lesson = toLesson(story);
    expect(lesson.context).toBe('Premise');
    expect(lesson.tasks.map((task) => [task.key, task.position, task.chapter])).toEqual([
      ['0-0', 0, 0],
      ['0-1', 1, 0],
      ['1-0', 2, 1],
    ]);
    expect(lesson.chapters[1].objectives).toEqual(['x']);
  });
});
