import { globalIgnores } from "eslint/config"
import pluginJs from "@eslint/js"
import typescriptEslint from "typescript-eslint"
import pluginTurbo from "eslint-plugin-turbo"

export default [
  globalIgnores(["node_modules/", ".turbo/", "dist/"]),
  pluginJs.configs.recommended,
  ...typescriptEslint.configs.recommended,
  {
    plugins: { turbo: pluginTurbo },
    rules: {
      "turbo/no-undeclared-env-vars": "warn",
    },
  },
]