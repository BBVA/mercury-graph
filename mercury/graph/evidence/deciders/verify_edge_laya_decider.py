from .laya_decider import LayaDecider
from .verify_edge_system_one_prompter import VerifyEdgeSystemOnePrompter


class VerifyEdgeLayaDecider(LayaDecider):
	""" A [`Decider`][mercury.graph.evidence.Decider] that answers `verify_edge` with a local Laya model: whether a text states a
	relation of the ontology from one node to another.

	The state and the question are created by
	[`VerifyEdgeSystemOnePrompter`][mercury.graph.evidence.deciders.VerifyEdgeSystemOnePrompter]. The answer is
	`{"score": <the probability of yes>, "stated": score >= threshold}`.

	Its configuration and how it loads the model are those of [`LayaDecider`][mercury.graph.evidence.deciders.LayaDecider].

	Args:
		schema (str): a schema (a unique name) to use for the Decider's ID.
		extra_args (dict): the configuration for the Decider.
		endpoint (Agentic): an optional Endpoint. It becomes part of the Decider's ID and is available via `self.endpoint`. If not
			provided, the Decider becomes its own Endpoint.
		logger (list): an optional logger to use for logging events. It must provide an `append()` method to add new events.
	"""

	PROMPTER = VerifyEdgeSystemOnePrompter
