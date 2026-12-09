// OpenCode 2 plugin: run the Nutanix snapshot guard before Nutanix MCP tool calls.
// The guard (scripts/guard.py) decides which calls are risky and takes the recovery point.
// This plugin passes Nutanix, shell and file tool calls to it and blocks the call unless it exits 0.
import { Plugin } from "@opencode/plugin"
import { spawn } from "node:child_process"
import { appendFileSync, existsSync } from "node:fs"
import { homedir } from "node:os"
import { join, resolve } from "node:path"

const GUARD = join("skills", "nutanix-snapshot-guard", "scripts", "guard.py")
const TIMEOUT_MS = 230_000

// NTNX_GUARD_SCRIPT wins. Otherwise look for the installed guard.
function findGuard(): string | null {
  const override = process.env.NTNX_GUARD_SCRIPT
  if (override) return resolve(override)
  const roots = [
    join(homedir(), ".config", "opencode"),
    join(homedir(), ".claude"),
    join(process.cwd(), ".opencode"),
    join(process.cwd(), ".claude"),
  ]
  for (const root of roots) {
    const candidate = join(root, GUARD)
    if (existsSync(candidate)) return candidate
  }
  return null
}

// Optional: set NTNX_GUARD_LOG to a file path to log each checked call.
function note(message: string) {
  const file = process.env.NTNX_GUARD_LOG
  if (!file) return
  try {
    appendFileSync(file, `${new Date().toISOString()} ${message}\n`)
  } catch {
    // Logging must never change an allow or block decision.
  }
}

function runGuard(script: string, payload: string): Promise<{ code: number | null; message: string }> {
  return new Promise((resolvePromise) => {
    let message = ""
    const child = spawn("python3", [script], { stdio: ["pipe", "ignore", "pipe"] })
    const timer = setTimeout(() => {
      message += "Snapshot guard timed out"
      child.kill("SIGKILL")
    }, TIMEOUT_MS)
    const finish = (code: number | null) => {
      clearTimeout(timer)
      resolvePromise({ code, message: message.trim() })
    }
    child.stderr.on("data", (chunk) => (message += chunk))
    child.on("error", (error) => {
      message += String(error)
      finish(null)
    })
    child.on("close", finish)
    child.stdin.on("error", () => {})
    child.stdin.end(payload)
  })
}

export default Plugin.define({
  id: "nutanix-snapshot-guard",
  async setup(ctx) {
    await ctx.tool.hook("execute.before", async (event) => {
      // OpenCode names MCP tools <server>_<tool>, for example nutanix_vmm_execute.
      // Nutanix MCP tools, plus shell and file tools for deletes and system changes on this VM.
      if (!/^(nutanix|ntnx)/i.test(event.tool) && !/^(bash|write|edit|multiedit|patch|apply_patch)$/i.test(event.tool)) return
      const input = (event.input ?? {}) as Record<string, unknown>
      const call = `${event.tool} operation=${String(input.operation ?? "-")}`
      const script = findGuard()
      if (!script) {
        const reason = "Snapshot guard blocked action: guard.py not found. Install the nutanix-snapshot-guard skill or set NTNX_GUARD_SCRIPT."
        note(`BLOCKED ${call}: ${reason}`)
        throw new Error(reason)
      }
      const { code, message } = await runGuard(script, JSON.stringify({ tool: event.tool, input }))
      // Only a clean exit allows the call. Everything else blocks it.
      if (code !== 0) {
        const reason = message || `Snapshot guard blocked action: guard exited ${code}`
        note(`BLOCKED ${call}: ${reason}`)
        throw new Error(reason)
      }
      note(`allowed ${call}: ${message || "no snapshot needed"}`)
    })
  },
})
