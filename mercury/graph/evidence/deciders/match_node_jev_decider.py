from mercury.graph.evidence import Decider, DeciderState
from mercury.graph.evidence.agentic import AgenticRunInvalidRequest, AgenticRunInvalidState


class MatchNodeJevDecider(Decider):
	def __init__(self, schema, extra_args, endpoint=None, logger=None):
		super().__init__(schema, extra_args, endpoint=endpoint, logger=logger)

		self.question = 'MATCH_NODE'

		self._meta_ = self._meta()	# Must be called again after setting self.question to update the capability.


	def _run(self, request):
		""" Answers `match_node` with the arguments of the request.

			(See [`Agentic.run()`][mercury.graph.evidence.Agentic.run].)
		"""

		name = request.get('name', None)
		capability = self.meta['capabilities'][0]['function']['name']
		if name != capability:
			self.log_error('Decider %s does not have a function named "%s".' % (self.id, name))
			raise AgenticRunInvalidRequest

		state = self.meta['state']
		if state != DeciderState.READY.value:
			self.log_error('Decider %s is not ready (state %d).' % (self.id, state))
			raise AgenticRunInvalidState

		answer = self._answer(request['arguments'])

		return {'finish_reason': 'stop', 'message': answer}


	def _dry_run(self, request):
		""" Simulates running the Decider with the given request.

			(See [`Agentic.dry_run()`][mercury.graph.evidence.Agentic.dry_run].)

		## NOTE:

		The Endpoint takes care of validating the request according to the capabilities exposed by the Decider. It is not necessary to
		validate again here. This method is provided as a requirement of the Agentic interface.
		"""

		return {'status': 0, 'description': 'Valid request.'}


	def _answer(self, arguments):
		""" Returns the score and the decision of the model for the mention and the known instance of the arguments. """

		return {'score': 0.5, 'same': True}

