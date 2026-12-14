import logging, warnings

from mercury.graph.evidence import Decider, DeciderState
from mercury.graph.evidence.agentic import AgenticRunInvalidRequest, AgenticRunInvalidState


class LayaDecider(Decider):
	""" The base of the [`Decider`][mercury.graph.evidence.Decider]s that answer with a local Laya model.

	It is not a Decider by itself: it answers no question. A subclass sets `PROMPTER`, a subclass of
	[`SystemOnePrompter`][mercury.graph.evidence.deciders.SystemOnePrompter], which gives the question the Decider answers, the state and
	the question asked to the model, and the answer. This class implements the rest: `pilot()` loads the model, `_run()` checks the
	request and the state, asks the model the question of the prompter, reads the score of its result and decides with the threshold,
	and `close()` releases the model.

	Laya answers a yes/no question about a state (its input, a JSON object) with the probability of "yes". If the state does not fit the
	model, Laya cuts it from the end, and the cut is logged.

	The answer is `{"score": <the probability of yes>, <the decision>: score >= threshold}`, where the name of the decision is the
	`ANSWER` of the prompter (e.g., "same").

	Its configuration (`extra_args`) is:

	- "description" (optional): exposed in the metadata of the Decider. It can be a string or a list of strings.
	- "model" (mandatory): the model to load (e.g., "convaiinnovations/laya").
	- "threshold" (optional): the score from which the decision is yes (0.5 by default).
	- "subfolder", "device" and "revision" (optional): passed to `laya.load()` when they are not null (e.g., "subfolder":
	  "typed-decisions" loads that checkpoint of the model).

	Every Laya Decider loads its own model. Laya requires Python 3.10 or later and is not installed with mercury-graph: install it with
	`pip install laya`.

	Args:
		schema (str): a schema (a unique name) to use for the Decider's ID.
		extra_args (dict): the configuration for the Decider.
		endpoint (Agentic): an optional Endpoint. It becomes part of the Decider's ID and is available via `self.endpoint`. If not
			provided, the Decider becomes its own Endpoint.
		logger (list): an optional logger to use for logging events. It must provide an `append()` method to add new events.
	"""

	PROMPTER	  = None							# Set by subclasses.
	MODEL_OPTIONS = ['subfolder', 'device', 'revision']	# Passed to laya.load() when they are not None.
	THRESHOLD	  = 0.5

	def __init__(self, schema, extra_args, endpoint = None, logger = None):
		super().__init__(schema, extra_args, endpoint = endpoint, logger = logger)

		self.question = self.PROMPTER.QUESTION

		self._meta_ = self._meta()	# Must be called again after setting self.question to update the capability.
		self._model = None


	def _run(self, request):
		""" Answers the question of the Decider with the arguments of the request.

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


	def _answer(self, arguments):
		""" Returns the answer of the model to the question of the prompter about the arguments. """

		laya_state = self.PROMPTER.create_state(arguments)
		result	   = self._model.predict(laya_state, self.PROMPTER.QUESTIONS)

		self._log_cut(result)

		score  = self._read_score(result)
		answer = self._decide(score)

		return answer


	def _read_score(self, result):
		""" Returns the score of the result of the model: the probability of yes of the question of the prompter. """

		answers = result['answers']
		score	= float(answers[self.PROMPTER.ANSWER]['noul'])

		return score


	def _decide(self, score):
		""" Returns the answer of the Decider: the score and the decision, yes from the threshold on. """

		threshold = self.conf.get('threshold', self.THRESHOLD)

		answer = {'score': score}
		answer[self.PROMPTER.ANSWER] = score >= threshold

		return answer


	def _log_cut(self, result):
		""" Logs that the model cut the state, if it did. """

		usage = result.get('usage', {})
		if not usage.get('truncated', False):
			return

		dropped = usage.get('state_tokens_dropped', '?')
		self.log_message('Decider %s: the state did not fit the model and %s tokens were cut from its end.' % (self.id, dropped))


	def _dry_run(self, request):
		""" Simulates running the Decider with the given request.

			(See [`Agentic.dry_run()`][mercury.graph.evidence.Agentic.dry_run].)

		## NOTE:

		The Endpoint takes care of validating the request according to the capabilities exposed by the Decider. It is not necessary to
		validate again here. This method is provided as a requirement of the Agentic interface.
		"""

		return {'status': 0, 'description': 'Valid request.'}


	def pilot(self, intent, just_once = False):
		""" Pilots the Decider to a new state based on the given intent: loading the model makes it ready.

		(See [`Agentic.pilot()`][mercury.graph.evidence.Agentic.pilot].)
		"""

		if self.meta['state'] < 0:
			self.log_error('Decider %s is in error state %d' % (self.id, self._meta_['state']))

			return

		while self._meta_['state'] < intent:
			if self._meta_['state'] == DeciderState.INITIAL.value:
				self._meta_['state'] = self._pilot_model()

				if self._meta_['state'] < 0 or just_once:
					break

			if self._meta_['state'] == DeciderState.MODEL_LOADED_OK.value:
				self._meta_['state'] = DeciderState.READY.value

				if just_once:
					break


	def _pilot_model(self):
		""" Loads the model and returns the new state: MODEL_LOADED_OK or, logging the problem, ERR_MODEL_INIT. """

		name = self.conf.get('model', None)
		if name is None:
			self.log_error('"model" is missing in the configuration of Decider %s.' % self.id)

			return DeciderState.ERR_MODEL_INIT.value

		load = self._import_load()
		if load is None:
			self.log_error('Laya is not installed (laya.load cannot be imported) for Decider %s.' % self.id)

			return DeciderState.ERR_MODEL_INIT.value

		options = self._model_options()

		try:
			self._model = self._load_model(load, name, options)

		except Exception as e:
			self.log_error('Failed to load model "%s" in Decider %s: %s' % (name, self.id, str(e)))

			return DeciderState.ERR_MODEL_INIT.value

		return DeciderState.MODEL_LOADED_OK.value


	def _import_load(self):
		""" Returns laya.load, or None if it cannot be imported. """

		try:
			from laya import load

		except ImportError:
			return None

		return load


	def _model_options(self):
		""" Returns the options of the configuration to pass to `laya.load()`: those that are not None. """

		options = {}
		for option in self.MODEL_OPTIONS:
			value = self.conf.get(option, None)
			if value is not None:
				options[option] = value

		return options


	def _load_model(self, load, name, options):
		""" Returns the model loaded with the options, with the logs and warnings of the libraries silenced while loading. """

		previous_disable_level = logging.root.manager.disable
		logging.disable(logging.WARNING)

		try:
			with warnings.catch_warnings():
				warnings.simplefilter('ignore')

				model = load(name, **options)

		finally:
			logging.disable(previous_disable_level)

		return model


	def close(self, endpoint_locked):
		""" Closes the Decider and releases the model. It has no state to persist.

		(See [`Agentic.close()`][mercury.graph.evidence.Agentic.close].)
		"""

		self._model = None
