import { useRef } from 'react';
import { tokenize } from '@/lib/sqlTokens';
import classes from './SqlEditor.module.css';

interface SqlEditorProps {
  value: string;
  onChange: (value: string) => void;
  // Called on Ctrl+Enter or Cmd+Enter.
  onRun?: () => void;
  placeholder?: string;
  label: string;
}

// An editable SQL box with syntax colouring. A transparent textarea sits on top
// of a highlighted copy of the same text, so typing, selection and the caret
// are all native. Line numbers sit in a gutter that scrolls with the text.
export function SqlEditor({ value, onChange, onRun, placeholder, label }: SqlEditorProps) {
  const mirror = useRef<HTMLPreElement>(null);
  const gutter = useRef<HTMLDivElement>(null);
  const lineCount = value.split('\n').length;
  const lines = Math.min(Math.max(lineCount, 5), 22);

  return (
    <div className={classes.editor} style={{ height: `calc(${lines} * 1.6em + 1.5rem)` }}>
      <div ref={gutter} className={classes.gutter} aria-hidden="true">
        {Array.from({ length: Math.max(lineCount, 1) }, (_, index) => (
          <span key={index}>{index + 1}</span>
        ))}
      </div>
      <div className={classes.text}>
        <pre ref={mirror} className={classes.mirror} aria-hidden="true">
          {tokenize(value).map((token, index) => (
            <span key={index} className={classes[token.kind]}>
              {token.text}
            </span>
          ))}
          {'\n'}
        </pre>
        <textarea
          className={classes.input}
          value={value}
          aria-label={label}
          placeholder={placeholder}
          spellCheck={false}
          autoCapitalize="off"
          autoCorrect="off"
          onChange={(event) => onChange(event.currentTarget.value)}
          onScroll={(event) => {
            const { scrollTop, scrollLeft } = event.currentTarget;
            if (mirror.current) {
              mirror.current.scrollTop = scrollTop;
              mirror.current.scrollLeft = scrollLeft;
            }
            if (gutter.current) {
              gutter.current.scrollTop = scrollTop;
            }
          }}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
              event.preventDefault();
              onRun?.();
            }
          }}
        />
      </div>
    </div>
  );
}
