from .system_one_prompter import SystemOnePrompter


class VerifyEdgeSystemOnePrompter(SystemOnePrompter):
	""" This class handles the conversion of arguments for a `verify_edge` question using the System One API shared by JEV, Laya and
	possibly other models.

	[`VerifyEdgeLayaDecider`][mercury.graph.evidence.deciders.VerifyEdgeLayaDecider] and
	[`VerifyEdgeJevDecider`][mercury.graph.evidence.deciders.VerifyEdgeJevDecider] both use this class to formulate the question.

	The state has the node at the start of the edge (`src`: `id` and `mentions`), the `relation` (`id` and `definition`), the node at
	the end (`dst`), the `text` and the `context` of the question, if any, in that order: if the state does not fit, the model cuts it
	from the end, so the context and then the text are cut first, and the edge asked about is never lost. The question `stated` asks for
	the probability that the text states the relation from `src` to `dst`, not only suggests it or presupposes it to identify one of
	the nodes.
	"""

	QUESTION = 'VERIFY_EDGE'
	ANSWER	 = 'stated'

	QUESTIONS = {
		'stated': {
			'type': 'noul',
			'instructions': 'Does the text state that the relation holds from src to dst?',
			'criteria': {
				'true': 'the text states the relation between src and dst',
				'false': 'the text does not state it: it only suggests it, presupposes it to identify src or dst (e.g., "the principal '
						 'of the school"), or says nothing about it'
			}
		}
	}

	@staticmethod
	def create_state(arguments):
		""" Returns the state of the arguments of `verify_edge`: the edge (src, relation and dst), the text and the context, in that
		order.

		Args:
			arguments (dict): the arguments of `verify_edge`: the `text`, `src` and `dst` (`id` and `mentions`), the `relation` (`id`
				and `definition`) and, optionally, the `context`.

		Returns:
			(dict): the state that the model decides on.
		"""

		src = arguments['src']
		start = {'id': src['id'], 'mentions': src['mentions']}

		relation = arguments['relation']
		asked = {'id': relation['id'], 'definition': relation['definition']}

		dst = arguments['dst']
		end = {'id': dst['id'], 'mentions': dst['mentions']}

		laya_state = {'src': start, 'relation': asked, 'dst': end, 'text': arguments['text']}
		if 'context' in arguments:
			laya_state['context'] = arguments['context']

		return laya_state
