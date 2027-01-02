// Run on every change (see .github/workflows). A function in a page once took
// the name of the one it was meant to call, so it called itself: the page said
// "Sent for approval" and sent nothing. This check refuses such a name.
import ts from "typescript-eslint";

export default [{
  files: ["**/*.{ts,tsx}"],
  languageOptions: { parser: ts.parser },
  plugins: { "@typescript-eslint": ts.plugin },
  linterOptions: { reportUnusedDisableDirectives: "off", noInlineConfig: true },
  rules: { "@typescript-eslint/no-shadow": ["error", { allow: ["e", "a", "subjects", "Rich"] }] },
}];
