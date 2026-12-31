import { useEffect, useState } from "react";
import { chooseRepository, getCodexStatus, openCodexLogin, startPlannerChat, cancelPlannerChat, subscribeToLoop, type BridgeMessage, type ChatMessage, type CodexStatus } from "./lib/loopApi";

const STORAGE_KEY = "loop.2.0.conversation";
const WELCOME_KEY = "loop.2.0.welcome-seen";
const WORKSPACE_KEY = "loop.2.0.workspace";

function id(prefix: string) { return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2)}`; }
function loadConversation(): ChatMessage[] { try { const value = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]"); return Array.isArray(value) ? value.filter((item) => item && (item.role === "user" || item.role === "assistant") && typeof item.content === "string") : []; } catch { return []; } }

function App() {
  const [messages, setMessages] = useState<ChatMessage[]>(loadConversation);
  const [draft, setDraft] = useState(""); const [workspace, setWorkspace] = useState(() => localStorage.getItem(WORKSPACE_KEY) || "");
  const [connection, setConnection] = useState<CodexStatus | null>(null); const [pending, setPending] = useState(false);
  const [requestId, setRequestId] = useState(""); const [notice, setNotice] = useState("");
  const [showWelcome, setShowWelcome] = useState(() => !localStorage.getItem(WELCOME_KEY));
  useEffect(() => { localStorage.setItem(STORAGE_KEY, JSON.stringify(messages)); }, [messages]);
  useEffect(() => { if (workspace) localStorage.setItem(WORKSPACE_KEY, workspace); else localStorage.removeItem(WORKSPACE_KEY); }, [workspace]);
  useEffect(() => { getCodexStatus().then(setConnection).catch((error) => setConnection({ connected: false, category: "codex", message: String(error) })); }, []);
  useEffect(() => { let unlisten: (() => void) | undefined; subscribeToLoop((event: BridgeMessage) => {
    if (event.type === "planner_response" && event.request_id === requestId) { setMessages((current) => [...current, { id: id("assistant"), role: "assistant", content: event.message, usage: event.usage }]); setPending(false); setRequestId(""); setNotice(""); }
    if (event.type === "planner_error" && event.request_id === requestId) { setPending(false); setRequestId(""); setNotice(`${event.title}: ${event.next_action || event.message}`); }
  }).then((fn) => { unlisten = fn; }).catch(() => undefined); return () => unlisten?.(); }, [requestId]);
  const finishWelcome = () => { localStorage.setItem(WELCOME_KEY, "1"); setShowWelcome(false); };
  const login = async () => { setNotice("Codex sign-in opened. Finish there, then choose Check connection."); try { await openCodexLogin(); } catch (error) { setNotice(String(error)); } };
  const refreshConnection = async () => { setNotice("Checking Codex connection…"); try { const result = await getCodexStatus(); setConnection(result); setNotice(result.connected ? "Codex is connected." : (result.message || "Codex needs attention.")); } catch (error) { setNotice(String(error)); } };
  const selectWorkspace = async () => { const selected = await chooseRepository(); if (selected) { setWorkspace(selected); setNotice(""); } };
  const newChat = () => { if (pending) return; setMessages([]); setDraft(""); setNotice(""); localStorage.removeItem(STORAGE_KEY); };
  const send = async () => { const content = draft.trim(); if (!content || pending) return; if (!connection?.connected) { await login(); return; } const next = [...messages, { id: id("user"), role: "user" as const, content }]; setMessages(next); setDraft(""); setPending(true); setNotice(""); const nextRequestId = id("planner"); setRequestId(nextRequestId); try { await startPlannerChat({ request_id: nextRequestId, messages: next, ...(workspace ? { workspace } : {}) }); } catch (error) { setPending(false); setRequestId(""); setNotice(`Planner could not start: ${String(error)}`); } };
  const cancel = async () => { if (!requestId) return; try { await cancelPlannerChat(requestId); } finally { setPending(false); setRequestId(""); setNotice("Planner response cancelled. Your conversation is preserved."); } };

  return <div className="loop-window">
    {showWelcome && <div className="welcome" role="dialog" aria-label="Welcome to Loop"><div className="welcome-mark">∞</div><p>Let agents plan and work with you.</p><button onClick={finishWelcome}>Continue</button></div>}
    <aside className="sidebar"><div className="wordmark"><span>∞</span><strong>Loop</strong></div><button className="new-chat" onClick={newChat}>＋ <span>New chat</span></button><nav aria-label="Loop sections"><button className="disabled-nav" disabled title="Coming in a future release">▤ <span>Workflows</span><b>⌕</b></button><button className="disabled-nav" disabled title="Coming in a future release">♙ <span>Agents</span><b>⌕</b></button><button className="disabled-nav" disabled title="Coming in a future release">◉ <span>Decisions</span><b>⌕</b></button><button className="disabled-nav" disabled title="Coming in a future release">▥ <span>Efficiency</span><b>⌕</b></button></nav><div className="sidebar-bottom">{connection?.connected ? <button className="account" onClick={refreshConnection}>◉ Codex connected</button> : <button className="login-link" onClick={login}>♙ <span>Log in</span></button>}</div></aside>
    <main className="home"><div className="chat-area">{messages.length === 0 ? <div className="home-mark">∞</div> : <div className="messages" aria-live="polite">{messages.map((message) => <article className={`message ${message.role}`} key={message.id}><div className="message-role">{message.role === "assistant" ? "Planner" : "You"}</div><p>{message.content}</p>{message.usage && <small>{message.usage.total_tokens.toLocaleString()} tokens · {message.usage.usage_source}</small>}</article>)}{pending && <article className="message assistant"><div className="message-role">Planner</div><p className="typing">Thinking…</p><button className="cancel" onClick={cancel}>Cancel</button></article>}</div>}</div><div className="composer-wrap"><div className="composer"><textarea aria-label="Message Planner" value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); send(); } }} placeholder="What should we work on?" rows={2} disabled={pending} /><div className="composer-controls"><button className="workspace" onClick={selectWorkspace}>▱ <span>{workspace ? workspace.split("/").pop() : "Workspace"}</span>⌄</button><span className="mode">Auto⌄</span><button className="send" aria-label="Send message" onClick={send} disabled={!draft.trim() || pending}>↑</button></div></div>{notice && <div className="notice" role="status">{notice}{!connection?.connected && <button onClick={refreshConnection}>Check connection</button>}</div>}</div></main>
  </div>;
}

export default App;
