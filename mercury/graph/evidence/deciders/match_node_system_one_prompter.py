from .system_one_prompter import SystemOnePrompter


class MatchNodeSystemOnePrompter(SystemOnePrompter):
	""" This class handles the conversion of arguments for a `match_node` question using the System One API shared by JEV, Laya and
	possibly other models.

	[`MatchNodeLayaDecider`][mercury.graph.evidence.deciders.MatchNodeLayaDecider] and
	[`MatchNodeJevDecider`][mercury.graph.evidence.deciders.MatchNodeJevDecider] both use this class to formulate the question.

	The state has the known instance (`id`, `description` and `names`, if any), the mention (`mention`, `type`, the
	`type_definition` and `texts`, if any) and the `context` of the question, if any, in that order: if the state does not fit the
	model cuts it from the end, so the context and then the texts are cut first. The question `same` asks for the probability
	that the mention is the known instance, and the answer is `{"score", "same"}`.
	"""

	QUESTION = 'MATCH_NODE'
	ANSWER	 = 'same'

	QUESTIONS = {
		'same': {
			'type': 'noul',
			'instructions': 'Does the mention refer to the same real-world entity as the known instance?',
			'criteria': {
				'true': 'the mention refers to the known instance',
				'false': 'the mention refers to a different entity'
			}
		}
	}

	@staticmethod
	def create_state(arguments):
		""" Returns the state of the arguments of `match_node`: the known instance, the mention and the context, in that order.

		Args:
			arguments (dict): the arguments of `match_node`: the `node` (the known instance), the `mention` and, optionally, the
				`context`.

		Returns:
			(dict): the state that Laya decides on.
		"""

		node  = arguments['node']
		known = {'id': node['id'], 'description': node['description']}
		if 'names' in node:
			known['names'] = node['names']

		mention = arguments['mention']
		found	= {'mention': mention['mention'], 'type': mention['type'], 'type_definition': mention.get('definition', None)}
		if 'texts' in mention:
			found['texts'] = mention['texts']

		laya_state = {'known_instance': known, 'mention': found}
		if 'context' in arguments:
			laya_state['context'] = arguments['context']

		return laya_state
