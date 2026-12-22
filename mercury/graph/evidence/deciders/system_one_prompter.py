class SystemOnePrompter:
	""" The base of the prompters of the System One API, shared by JEV, Laya and possibly other models.

	A model of the System One API answers questions about a state (a JSON object): each question has a name, and the answer of a
	question of type "noul" is the probability of "yes". A prompter converts the arguments of one
	[`Question`][mercury.graph.evidence.Question] into a state and a question for the model: it only formulates the question. The
	Deciders of a model (e.g., [`LayaDecider`][mercury.graph.evidence.deciders.LayaDecider]) use the prompter of their question: they
	call the model, read the score of its result and compare it with their threshold.

	It is not a prompter by itself. A subclass defines:

	- `QUESTION`: the key of the Question it formulates (e.g., "MATCH_NODE"),
	- `ANSWER`: the name of its question for the model (e.g., "same"). The Decider reads the score of the result of the model under
	  this name, and names its decision after it,
	- `QUESTIONS`: the questions asked to the model, `{ANSWER: {"type": "noul", "instructions", "criteria"}}`,
	- `create_state(arguments)`: the state for the arguments of the Question.
	"""

	QUESTION  = None
	ANSWER	  = None
	QUESTIONS = {}

	@staticmethod
	def create_state(arguments):
		""" Returns the state of the arguments of the Question. A subclass must implement it.

		Args:
			arguments (dict): the arguments of the Question.

		Returns:
			(dict): the state that the model decides on.
		"""

		raise NotImplementedError

