"""The viewer's "How it works" page (issue #40): fixed text, written here and placed into the site by viewer/build.py.

The page explains the pipeline and how to read the scores. It carries no result, no amount, no tool result and no
patient detail, so it is the same page in every build (with the agent's runs, with fixture runs, with none). Every
number a reader needs is on the index and in the results report, where the scorer put it; tests/test_readme.py
refuses any number here that it cannot work out from results/.
"""

from __future__ import annotations

PAGE = "how-it-works.html"
TITLE = "How it works: denials triage replay"
LINK = "How it works"

BODY = """<nav><a href="index.html">All scenarios</a> <a href="explainer.html">Explainer</a></nav>
<h1>How it works</h1>
<p class="note">A synthetic claims sandbox and a denials triage agent. The claim says what was done; the remit says
what was paid; the agent explains the gap and a person decides what to do about it.</p>
<section id="roles">
<h2>Who does what</h2>
<ul>
<li><strong>Code computes.</strong> The simulator and the tools work out every amount: what was charged, paid and
adjusted, and the dollars at stake. The agent copies amounts from tool results and never works one out.</li>
<li><strong>The agent proposes.</strong> It reads one claim's remittance through read-only tools and proposes a root
cause and a route, citing the tool call behind each statement. It has no tool that can resubmit, appeal, write off
or bill.</li>
<li><strong>A person decides.</strong> A billing specialist accepts, overrides or escalates each proposal. Only those
decisions are written to the hash-chained audit log.</li>
</ul>
</section>
<section id="pipeline">
<h2>From a scenario to a score</h2>
<ol>
<li>A scenario spec holds a claim, a payer and a label that says why the claim was rejected, denied or adjusted
(<code>data/scenarios/</code>).</li>
<li>A payer simulator applies the invented rules of the fictional payers SH Plan A, B and C. A claim that fails a
front-end edit gets a rejecting acknowledgment and is never processed; any other claim is adjudicated into a
remittance.</li>
<li>The claim, the acknowledgment and the remittance are written as X12 files in a teaching subset: 837P, 277CA and
835 (<code>data/x12/</code>).</li>
<li>The agent investigates with its tools: <code>get_remit_claim</code>, <code>get_acknowledgment</code>,
<code>get_claim</code>, <code>lookup_code</code>, <code>get_payer_rules</code>, <code>get_coverage</code>,
<code>find_prior_claims</code> and <code>compute_dollars_at_stake</code>. Tools return patient IDs, never names.</li>
<li>A grounding checker reads the proposal: every statement must cite a tool call of the same run, every number in a
statement must be in the result it cites, and the dollars at stake must be the tool's own figure. A proposal that
fails is counted as failed; nothing is repaired.</li>
<li>The proposal goes to the human decision queue with its evidence.</li>
<li>A scorer compares the agent and a rule-based baseline with the labels. The baseline maps codes to a class and a
route and calls no tools.</li>
</ol>
</section>
<section id="replay">
<h2>What this site shows</h2>
<p>Each scenario page reads top to bottom: the scenario, the payer's answer, the proposal with the tool calls it
cites, the label, and the baseline. Tool results are shown as the tools gave them, except that a patient's birth
date, sex and address are left out; each call that had something left out says so. Proposals are replayed from recordings of the agent's runs. Building or opening
this site calls no model and needs no key; this is replay only.</p>
</section>
<section id="reading">
<h2>How to read the scores</h2>
<ul>
<li>The baseline is perfect on root cause on this corpus by construction: the scenarios are generated from payer
rules whose codes <code>data/codes/mapping.yaml</code> classifies, and the baseline reads the same mapping. A tie on
root cause is the ceiling. The comparison that carries information is the route, where the choice can need evidence
beyond the codes.</li>
<li>The corpus is small and synthetic. The dev split was used to tune the prompt. The test split was held
out, then run and read: it is spent, so a later change scored on it is no longer a held-out result.</li>
<li>A grounded proposal is one whose citations and numbers check out, not one that is true.</li>
<li>The labels were written by a non-biller with AI help. Nobody with billing experience has certified them
(<code>data/labels_card.md</code>).</li>
</ul>
</section>
<section id="not">
<h2>What not to claim</h2>
<ul>
<li>No conformance with the X12 implementation guides (TR3). The files are a teaching subset.</li>
<li>No accuracy on real-world remittances. Payers, rules, patients and claims are invented.</li>
<li>No operational savings, and no fitness for production or for real claims.</li>
</ul>
</section>
<p class="note">Built by AI coding agents (Claude Code subagents) under an architect-defined harness. The harness
and its report are <code>docs/HARNESS_DESIGN.md</code> and <code>docs/HARNESS.md</code> in the repository.</p>
"""
