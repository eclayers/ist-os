"use client";

import Editor from "@monaco-editor/react";
import type * as MonacoNs from "monaco-editor";
import { useEffect, useRef } from "react";
import { MonacoBinding } from "y-monaco";
import type * as Y from "yjs";

export default function MonacoYjsClient({
  yText,
  awareness,
  theme,
}: {
  yText: Y.Text;
  awareness: unknown;
  theme: "dark" | "light";
}) {
  const editorRef = useRef<MonacoNs.editor.IStandaloneCodeEditor | null>(null);
  const bindingRef = useRef<MonacoBinding | null>(null);

  useEffect(() => {
    return () => {
      bindingRef.current?.destroy();
      bindingRef.current = null;
    };
  }, []);

  const handleMount = (editor: MonacoNs.editor.IStandaloneCodeEditor) => {
    editorRef.current = editor;
    const model = editor.getModel();
    if (!model) return;
    bindingRef.current?.destroy();
    bindingRef.current = new MonacoBinding(
      yText,
      model,
      new Set([editor]),
      awareness as never
    );
  };

  return (
    <div
      data-testid="monaco-editor-container"
      className="h-64 w-full border border-crisp overflow-hidden"
    >
      <Editor
        height="100%"
        defaultLanguage="typescript"
        theme={theme === "dark" ? "vs-dark" : "light"}
        onMount={handleMount}
        options={{
          minimap: { enabled: false },
          fontSize: 13,
          automaticLayout: true,
        }}
      />
    </div>
  );
}
