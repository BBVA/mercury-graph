import os, requests

from mercury.graph.evidence import Decider
from mercury.graph.evidence.agentic import AgenticRunInvalidRequest, AgenticRunInvalidState


class JevDecider(Decider):
	""" The base of the [`Decider`][mercury.graph.evidence.Decider]s that answer with the remote JEV API.

	It is not a Decider by itself: it answers no question. A subclass sets `PROMPTER`, a subclass of
	[`SystemOnePrompter`][mercury.graph.evidence.deciders.SystemOnePrompter], which gives the question the Decider answers and the state
	and the question sent to the API. This class implements the rest: `_run()` checks the request, builds the headers with the API key
	the first time and answers: it sends the question to the API, reads the score of its result and decides with the threshold.

	The answer is `{"score": <the probability of yes>, <the decision>: score >= threshold}`, where the name of the decision is the
	`ANSWER` of the prompter (e.g., "same").

	Its configuration (`extra_args`) is:

	- "description" (optional): exposed in the metadata of the Decider.
	- "url" (mandatory): the URL of the JEV API (e.g., "https://api.typesafe.ai/v1/systemone").
	- "api_key_storage" (mandatory): where the API key should be obtained. Set this to "env:JEV_API_KEY" to use the
	  `JEV_API_KEY` environment variable; keep the key itself out of the configuration.
	- "threshold" (optional): the score from which the decision is yes (0.5 by default).

	The environment variable must contain a valid key accepted by the API, and the machine running this Decider must have HTTPS access
	to the configured URL.

	Args:
		schema (str): a schema (a unique name) to use for the Decider's ID.
		extra_args (dict): the configuration for the Decider.
		endpoint (Agentic): an optional Endpoint. It becomes part of the Decider's ID and is available via `self.endpoint`. If not
			provided, the Decider becomes its own Endpoint.
		logger (list): an optional logger to use for logging events. It must provide an `append()` method to add new events.
	"""

	PROMPTER  = None	# Set by subclasses.
	THRESHOLD = 0.5

	def __init__(self, schema, extra_args, endpoint = None, logger = None):
		super().__init__(schema, extra_args, endpoint = endpoint, logger = logger)

		self.question = self.PROMPTER.QUESTION

		self.headers = None
		self.json	 = {'model': 'jev-latest', 'questions': self.PROMPTER.QUESTIONS}

		self.threshold = self.conf.get('threshold', self.THRESHOLD)

		self._meta_ = self._meta()	# Must be called again after setting self.question to update the capability.


	def _run(self, request):
		""" Answers the question of the Decider with the arguments of the request.

			(See [`Agentic.run()`][mercury.graph.evidence.Agentic.run].)
		"""

		name = request.get('name', None)
		capability = self.meta['capabilities'][0]['function']['name']
		if name != capability:
			self.log_error('Decider %s does not have a function named "%s".' % (self.id, name))
			raise AgenticRunInvalidRequest

		if self.headers is None:
			self._build_headers()

			if self.headers is None:
				self.log_error('Decider %s is not ready.' % (self.id))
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
		""" Returns the answer of the JEV API to the question of the prompter about the arguments.

		Args:
			arguments (dict): the arguments of the question of the Decider.

		Returns:
			(dict): the score and the decision.
		"""

		json = self.json.copy()
		json['state'] = self.PROMPTER.create_state(arguments)

		response = requests.post(self.conf['url'], headers = self.headers, json = json, timeout = 30)

		response.raise_for_status()
		result = response.json()

		score  = self._read_score(result)
		answer = self._decide(score)

		return answer


	def _read_score(self, result):
		""" Returns the score of the result of the API: the probability of yes of the question of the prompter. """

		answers = result['answers']
		score	= float(answers[self.PROMPTER.ANSWER]['noul'])

		return score


	def _decide(self, score):
		""" Returns the answer of the Decider: the score and the decision, yes from the threshold on. """

		answer = {'score': score}
		answer[self.PROMPTER.ANSWER] = score >= self.threshold

		return answer


	def _build_headers(self):
		""" Creates the attribute `self.headers` if the API KEY is successfully retrieved from the environment variable. """

		storage = self.conf.get('api_key_storage', None)
		if storage is None:
			self.log_error('Missing "api_key_storage" in the configuration of the Decider.')

			return

		prefix, _, key = storage.partition(':')
		if prefix != 'env':
			self.log_error('Invalid "api_key_storage" in the configuration of the Decider: it must be "env:<name>".')

			return

		api_key = os.environ.get(key, None)
		if api_key is None:
			self.log_error('Missing environment variable "%s" for the API key of the Decider.' % key)

			return

		self.headers = {'Authorization': 'Bearer %s' % api_key, 'Content-Type': 'application/json'}
