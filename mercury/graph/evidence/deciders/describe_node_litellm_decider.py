from .litellm_generative_decider import LitellmGenerativeDecider


class DescribeNodeLitellmDecider(LitellmGenerativeDecider):
	""" A Decider that writes an initial node description from a mention and its paragraph. """

	QUESTION = 'DESCRIBE_NODE'

	def _build_prompt(self, arguments):
		""" Returns the prompt to describe only the node identified by the mention. """

		type_data = arguments['type']
		prompt = 'Describe only the node identified by the mention.\n\n'
		prompt += 'Mention: %s\n' % arguments['mention']
		prompt += 'Type: %s\n' % type_data['id']
		prompt += 'Type definition: %s\n\n' % type_data['definition']
		prompt += 'Paragraph:\n%s' % arguments['text']

		return prompt
