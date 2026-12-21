from .litellm_generative_decider import LitellmGenerativeDecider


class UpdateDescriptionLitellmDecider(LitellmGenerativeDecider):
	""" A Decider that updates a node description with facts from a new paragraph. """

	QUESTION = 'UPDATE_DESCRIPTION'

	def _build_prompt(self, arguments):
		""" Returns the prompt to combine the current description with new facts from the paragraph. """

		type_data = arguments['type']
		prompt = 'Update the description of the node identified by the mention. Keep supported existing facts and add facts stated in '
		prompt += 'the new paragraph. If the paragraph contradicts an existing fact, use the newer statement.\n\n'
		prompt += 'Current description:\n%s\n\n' % arguments['description']
		prompt += 'Mention: %s\n' % arguments['mention']
		prompt += 'Type: %s\n' % type_data['id']
		prompt += 'Type definition: %s\n\n' % type_data['definition']
		prompt += 'New paragraph:\n%s' % arguments['text']

		return prompt
