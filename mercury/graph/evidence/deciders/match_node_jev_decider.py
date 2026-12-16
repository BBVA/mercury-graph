from .jev_decider import JevDecider
from .match_node_system_one_prompter import MatchNodeSystemOnePrompter


class MatchNodeJevDecider(JevDecider):
	""" A [`Decider`][mercury.graph.evidence.Decider] that answers `match_node` with the remote JEV API: whether a mention is a known
	instance.

	The state and the question are created by [`MatchNodeSystemOnePrompter`][mercury.graph.evidence.deciders.MatchNodeSystemOnePrompter].
	The answer is `{"score": <the probability of yes>, "same": score >= threshold}`.

	Its configuration and how it calls the API are those of [`JevDecider`][mercury.graph.evidence.deciders.JevDecider].

	Args:
		schema (str): a schema (a unique name) to use for the Decider's ID.
		extra_args (dict): the configuration for the Decider.
		endpoint (Agentic): an optional Endpoint. It becomes part of the Decider's ID and is available via `self.endpoint`. If not
			provided, the Decider becomes its own Endpoint.
		logger (list): an optional logger to use for logging events. It must provide an `append()` method to add new events.
	"""

	PROMPTER = MatchNodeSystemOnePrompter
