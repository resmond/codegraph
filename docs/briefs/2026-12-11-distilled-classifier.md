---
id: brief-2026-12-11-distilled-classifier
kind: brief
track: T2
status: journaled
read_first:
  - "the owner's note on the knowledge-graph community, 2026-12-11 (private; ask the owner)"
  - experiments/llm-pilot-dag/
  - experiments/static-dag/README.md
  - docs/boundaries.md
---
# Brief: distil expensive labels into a small classifier

**Journaled in the sift (2026-12-22, agreed by the owner):** kept as the ideas-journal entry "Distil expensive labels into a small classifier" (cadcam-kg `program/journal/ideas.md`, pipeline-and-graph; sift #18). Not active work: a brief comes from the entry when the owner decides to act on it.

**Acting repository:** codegraph. **Origin:** the knowledge-graph community scan (2026-12-11,
qt-graphkit-app research note above, X4): small targeted models in graph-building pipelines
(TrustGraph trains a DistilBERT classifier from labelled examples and serves it with
confidence). Research task R40 (cadcam-kg topic b).

## The idea
The dag-mutation question is answered today by LLMs (`experiments/llm-pilot-dag`, prompt v4,
Opus as reference, a hand-checked gold set) and by static rules (`experiments/static-dag`,
52/58), on 58 functions. Labelling every function in FreeCAD that way is slow (local models) or
costly (Claude). A small classifier trained on those labels, with the static features as inputs,
could label all candidates in minutes, and send only its low-confidence cases to an LLM.

## Steps (burn-down)
1. Labels: enough of them. 58 is too few to train on; widen the target set (e.g. every function
   that calls a mutation primitive within two calls, across `src/App` and then `src/Mod`) and
   label it with the cheapest answerer that scores well (static rules, then Haiku or the local
   Flash-Next for disagreements). Keep the hand-checked gold set out of training.
2. Features and model: the static features (calls, `mutates_via`, the `conditional` walk) plus
   the function body; candidates a gradient-boosted model on static features alone, and a small
   code encoder fine-tuned (ModernBERT, CodeBERT or UniXcoder class). Start with the simplest
   that beats the static rules on the gold set.
3. Confidence and routing: calibrate; below a threshold, route to an LLM; measure the share
   routed and the total cost against labelling all with the LLM.
4. Run over the widened set; results as L2 tags, each with its run record (provenance: model, version,
   confidence, tier `probabilistic`), validated against the schema before loading (R38).
5. Write up: accuracy on the gold set per answerer (static, classifier, classifier + routing,
   LLMs), cost and time; whether the pattern is worth a reusable runner step (roadmap item 10's
   runner) for other questions.

## Progress
- 2026-12-11, step 1 begun: `experiments/static-dag/flow_label.py` labels targets from C++
  control flow (schema 0.7) with no model: on the pilot's 58 it agrees with Opus as well as or
  better than the hand-tuned walk (first three fields 53 vs 52, `conditional` 54 vs 53). The
  wider set is `src/Mod/*/App/` (commands in its README); its records are gated by
  `cg-check-results` (R38, done). Still to do in step 1: the run over the wider set, and the
  cheapest model on the cases the flow labels cannot see (changes without a primitive call).

Training and wide labelling runs go in the night queue unless the owner asks for them now.
Where outputs live long-term follows R9 (the dataset repository).
