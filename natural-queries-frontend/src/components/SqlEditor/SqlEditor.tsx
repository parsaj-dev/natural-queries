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
// are all native.
export function SqlEditor({ value, onChange, onRun, placeholder, label }: SqlEditorProps) {
  const mirror = useRef<HTMLPreElement>(null);
  const lines = Math.min(Math.max(value.split('\n').length, 5), 22);

  return (
    <div className={classes.editor} style={{ height: `calc(${lines} * 1.6em + 1.5rem)` }}>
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
          if (mirror.current) {
            mirror.current.scrollTop = event.currentTarget.scrollTop;
            mirror.current.scrollLeft = event.currentTarget.scrollLeft;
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
  );
}
