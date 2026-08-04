import adsk.core
import adsk.fusion
from dataclasses import dataclass, field
import itertools
import math
import re
from typing import Union

from .fusion_brep_util import *
from .fusion_base_combines import BaseCombines
from .fusion_cf_addin import FusionCustomFeatureAddIn
from .fusion_util import *

try:
	log('fusion_box_joint.py module loaded')
except:
	# Application/UI may not be ready yet at import time.
	pass


def _logPoint(label: str, localPoint: adsk.core.Point3D, localToGlobal: adsk.core.Matrix3D):
	"""
	Log a point in both joint-local and global coordinates, for comparing the
	finger-joint math against what actually shows up in the model.
	"""
	globalPoint = localPoint.copy()
	globalPoint.transformBy(localToGlobal)
	log(f'BoxJoint: {label} local=({localPoint.x:.4f},{localPoint.y:.4f},{localPoint.z:.4f}) '
		f'global=({globalPoint.x:.4f},{globalPoint.y:.4f},{globalPoint.z:.4f})')


def _logVerticalEdge(label: str, x: float, z: float, minY: float, maxY: float, localToGlobal: adsk.core.Matrix3D):
	"""
	Log the vertical edge (full local-Y span, i.e. through the material's
	thickness) at a fixed local (x, z). This is exactly the kind of edge a
	future dogbone hole would be drilled along, so logging it now gives a
	head start on that feature.
	"""
	_logPoint(f'{label} bottom', adsk.core.Point3D.create(x, minY, z), localToGlobal)
	_logPoint(f'{label} top', adsk.core.Point3D.create(x, maxY, z), localToGlobal)


@dataclass
class BoxJointParameters:
	"""
	All parameter that define a specific box joint.

	Note that assignment of default values is deferred to instance creation time
	(using `default_factory`) rather than using static values because `Parameter` units
	will vary within the context of the current document and user preferences.
	"""
	faces: list[EntityRef] = field(default_factory=list)
	minFingers: Parameter = field(
		default_factory=lambda: Parameter(3))
	maxFingers: Parameter = field(
		default_factory=lambda: Parameter(33))
	minFingerWidth: Parameter = field(
		default_factory=lambda: Parameter.length(centimeters=cmOrIn(2.5, 1)))  # 2.5cm or 1"
	maxFingerWidth: Parameter = field(
		default_factory=lambda: Parameter.length(centimeters=cmOrIn(15, 6)))  # 15cm or 6"
	fingerRatio: Parameter = field(
		default_factory=lambda: Parameter(0.5))
	margin: Parameter = field(
		default_factory=lambda: Parameter.length(centimeters=0))
	clearanceAxial: Parameter = field(
		default_factory=lambda: Parameter.length(centimeters=0))
	clearanceLateral: Parameter = field(
		default_factory=lambda: Parameter.length(centimeters=0))
	halfBlind: bool = False
	blindDepthMode: str = 'percentage'  # 'percentage' or 'absolute'
	blindDepthPercent: Parameter = field(
		default_factory=lambda: Parameter(20))  # 20%
	blindDepthAbsolute: Parameter = field(
		default_factory=lambda: Parameter.length(centimeters=0.5))  # 5mm
	blindTipClearance: Parameter = field(
		default_factory=lambda: Parameter.length(centimeters=0))


class BoxJointAddIn(FusionCustomFeatureAddIn):
	"""
	The Box Joint Fusion Add-In.
	"""
	def __init__(self):
		super().__init__(
			baseCommandId='Suska_BoxJoint',
			name='Box Joint',
			createTooltip='Create box/finger joints between two or more bodies.',
			editTooltip='Edit box/finger joints between bodies.',
			resourceFolder='Resources/BoxJoint',
			toolbarControls=[
				{
					'workspace': 'FusionSolidEnvironment',
					'panel': 'SolidScriptsAddinsPanel',
				},
				{
					'workspace': 'FusionSolidEnvironment',
					'panel': 'SolidModifyPanel',
					'afterControl': 'FusionCombineCommand',
					'promote': True
				},
			],
		)

	def createInputs(self, command: adsk.core.Command, params: BoxJointParameters):
		inputs = command.commandInputs

		# Create the selection input to select the planar faces on solid bodies.
		# Note: Selections cannot be pre-populated now.
		facesSelectInput = inputs.addSelectionInput(
			'faces',
			'Faces',
			'Select outside faces of bodies to join.')
		facesSelectInput.addSelectionFilter('SolidFaces')
		facesSelectInput.tooltip = 'Select outside faces of bodies to join.'
		facesSelectInput.setSelectionLimits(2)  # At least two faces needed.

		fingersGroup = inputs.addGroupCommandInput('fingersGroup', 'Fingers')
		fingersGroup.isExpanded = True
		fingerInputs = fingersGroup.children

		input = fingerInputs.addIntegerSpinnerCommandInput(
			'minFingers', 'Min Fingers',
			min=3, max=99, spinStep=2,
			initialValue=int(clamp(params.minFingers.value, 3, 99)))
		input.expression = params.minFingers.expression
		input.tooltip = 'Fewest fingers allowed (must be odd).'
		input.tooltipDescription = (
			'Fewest fingers allowed (must be odd).<br><br>'
			'If the joined faces are too short to fit at least this many, no '
			'joint is created for that pair of faces.')

		input = fingerInputs.addIntegerSpinnerCommandInput(
			'maxFingers', 'Max Fingers',
			min=3, max=99, spinStep=2,
			initialValue=int(clamp(params.maxFingers.value, 3, 99)))
		input.expression = params.maxFingers.expression
		input.tooltip = 'Most fingers allowed (must be odd).'
		input.tooltipDescription = (
			'Most fingers allowed (must be odd).<br><br>'
			'A longer joint gets extra, narrower fingers instead of ever-wider '
			'ones, up to this limit.')

		input = fingerInputs.addValueInput(
			'minFingerWidth', 'Min Finger Width',
			unitType=params.minFingerWidth.units,
			initialValue=params.minFingerWidth.valueInput)
		input.minimumValue = 0
		input.isMinimumInclusive = False
		input.isMinimumLimited = True
		input.tooltip = 'Narrowest a finger is allowed to be.'
		input.tooltipDescription = (
			'Narrowest a finger is allowed to be.<br><br>'
			'Fingers are widened to fill the available length before Max '
			'Fingers is reached.')

		input = fingerInputs.addValueInput(
			'maxFingerWidth', 'Max Finger Width',
			unitType=params.maxFingerWidth.units,
			initialValue=params.maxFingerWidth.valueInput)
		input.minimumValue = 0
		input.isMinimumInclusive = False
		input.isMinimumLimited = True
		input.tooltip = 'Widest a finger is allowed to be.'
		input.tooltipDescription = (
			'Widest a finger is allowed to be.<br><br>'
			'Once fingers would exceed this, an extra pair of narrower fingers '
			'is added instead.')

		input = fingerInputs.addFloatSpinnerCommandInput(
			'fingerRatio', 'Finger Ratio',
			unitType=Parameter.UNITLESS, min=0.01, max=0.99, spinStep=0.1,
			initialValue=clamp(params.fingerRatio.value, 0.01, 0.99))
		input.expression = params.fingerRatio.expression
		input.tooltip = 'Splits the joint length between its two interleaved sets of fingers.'
		input.tooltipDescription = (
			'Splits the joint length between its two interleaved sets of '
			'fingers.<br><br>'
			'0.5 makes both sets the same width.<br>'
			'Moving away from 0.5 widens one set and narrows the other.')

		input = fingerInputs.addValueInput(
			'margin', 'Margin',
			unitType=params.margin.units,
			initialValue=params.margin.valueInput)
		input.minimumValue = 0
		input.isMinimumInclusive = True
		input.isMinimumLimited = True
		input.tooltip = 'Uncut length left at each end of the joint.'
		input.tooltipDescription = (
			'Uncut length left at each end of the joint, near the outer '
			'corners, before the first and after the last finger.<br><br>'
			'Applied evenly to both ends. The exact value is nudged slightly '
			'so a whole number of fingers still fits within Min/Max Finger '
			'Width.')

		clearanceGroup = inputs.addGroupCommandInput('clearanceGroup', 'Clearance')
		clearanceGroup.isExpanded = True
		clearanceInputs = clearanceGroup.children

		input = clearanceInputs.addValueInput(
			'clearanceAxial', 'Axial Clearance',
			unitType=params.clearanceAxial.units,
			initialValue=params.clearanceAxial.valueInput)
		input.minimumValue = 0
		input.isMinimumInclusive = True
		input.isMinimumLimited = True
		input.tooltip = 'Gap added along the length of each finger.'
		input.tooltipDescription = (
			'Gap added along the length of each finger, i.e. the direction the '
			'fingers are spaced side by side along the joint.<br><br>'
			'Split evenly on both sides of every finger, so mating fingers are '
			'not a tight interference fit lengthwise.<br><br>'
			'Compare to <b>Lateral Clearance</b>, which loosens the '
			'perpendicular direction instead.')

		input = clearanceInputs.addValueInput(
			'clearanceLateral', 'Lateral Clearance',
			unitType=params.clearanceLateral.units,
			initialValue=params.clearanceLateral.valueInput)
		input.minimumValue = 0
		input.isMinimumInclusive = True
		input.isMinimumLimited = True
		input.tooltip = 'Gap added between a finger\'s tip and the back of its socket.'
		input.tooltipDescription = (
			'Gap added in the other in-plane direction: how far a finger\'s '
			'tip sits from the back wall of its socket, measured from the '
			'joint\'s inner corner.<br><br>'
			'Loosens the fit front-to-back instead of side to side.<br><br>'
			'Compare to <b>Axial Clearance</b>, which loosens the fit along '
			'the length of the fingers instead.')

		blindGroup = inputs.addGroupCommandInput('blindGroup', 'Half Blind Joint')
		blindGroup.isExpanded = True
		blindInputs = blindGroup.children

		input = blindInputs.addBoolValueInput(
			'halfBlind', 'Enabled', True, '', params.halfBlind)
		input.tooltip = 'Do not cut fingers all the way through; leave material to hide the joint.'

		input = blindInputs.addDropDownCommandInput(
			'blindDepthMode', 'Blind Depth',
			adsk.core.DropDownStyles.TextListDropDownStyle)
		input.listItems.add('Percentage', params.blindDepthMode != 'absolute')
		input.listItems.add('Absolute', params.blindDepthMode == 'absolute')
		input.tooltip = 'How Blind Depth below is specified.'
		input.tooltipDescription = (
			'Whether Blind Depth below is given as a percentage of the '
			'material thickness or as an absolute distance.')

		input = blindInputs.addFloatSpinnerCommandInput(
			'blindDepthPercent', 'Blind Depth Percent',
			unitType=Parameter.UNITLESS, min=1, max=99, spinStep=5,
			initialValue=clamp(params.blindDepthPercent.value, 1, 99))
		input.expression = params.blindDepthPercent.expression
		input.tooltip = 'How much material thickness stays uncut near the visible face.'
		input.tooltipDescription = (
			'How much of the material thickness, as a percentage, stays uncut '
			'near the visible face to hide the joint.')

		input = blindInputs.addValueInput(
			'blindDepthAbsolute', 'Blind Depth Absolute',
			unitType=params.blindDepthAbsolute.units,
			initialValue=params.blindDepthAbsolute.valueInput)
		input.minimumValue = 0
		input.isMinimumInclusive = False
		input.isMinimumLimited = True
		input.tooltip = 'How much material thickness stays uncut near the visible face.'
		input.tooltipDescription = (
			'How much of the material thickness, as an absolute distance, '
			'stays uncut near the visible face to hide the joint.')

		input = blindInputs.addValueInput(
			'blindTipClearance', 'Tip Clearance',
			unitType=params.blindTipClearance.units,
			initialValue=params.blindTipClearance.valueInput)
		input.tooltip = 'Gap left between the tip of the finger and the bottom of the cavity.'
		input.tooltipDescription = (
			'Gap left between the tip of the finger and the bottom of the '
			'blind cavity.<br><br>'
			'0 means the finger touches the bottom.')
		input.minimumValue = 0
		input.isMinimumInclusive = True
		input.isMinimumLimited = True

		# For error message output.
		inputs.addTextBoxCommandInput('error', '', '', numRows=1, isReadOnly=True)

		self._updateBlindDepthVisibility(inputs)

	def _updateBlindDepthVisibility(self, commandInputs: adsk.core.CommandInputs):
		halfBlind = commandInputs.itemById('halfBlind').value
		isPercentage = commandInputs.itemById('blindDepthMode').selectedItem.name != 'Absolute'
		commandInputs.itemById('blindDepthMode').isVisible = halfBlind
		commandInputs.itemById('blindDepthPercent').isVisible = halfBlind and isPercentage
		commandInputs.itemById('blindDepthAbsolute').isVisible = halfBlind and not isPercentage
		commandInputs.itemById('blindTipClearance').isVisible = halfBlind

	def canSelect(self, entity, input: adsk.core.SelectionCommandInput) -> bool:
		if input.id == 'faces':
			# Must be a planar face on a solid body.
			if entity.geometry.surfaceType != adsk.core.SurfaceTypes.PlaneSurfaceType:
				return False
			if not entity.body.isSolid:
				return False
		return True

	def areInputsValid(self, commandInputs: adsk.core.CommandInputs) -> bool:
		self._updateBlindDepthVisibility(commandInputs)

		errorMessage = None
		try:
			for input in allInputs(commandInputs):
				if hasattr(input, 'isValidExpression') and not input.isValidExpression:
					raise UserInputError(input, 'is invalid')

			for inputId in 'minFingers', 'maxFingers':
				input = commandInputs.itemById(inputId)
				value = input.value
				if math.floor(value) != math.ceil(value):
					raise UserInputError(input, 'must be an integer')
				if int(value) & 1 == 0:
					raise UserInputError(input, 'must be odd')
		except UserInputError as error:
			errorMessage = f'<span style="color:red"><b>{error.input.name}</b> {error.message}.</span>'

		# Set error message only if it has changed.
		errorBox: adsk.core.TextBoxCommandInput = commandInputs.itemById('error')
		if errorMessage:
			if errorBox.text != withoutHtml(errorMessage):
				log(f'User input error: {withoutHtml(errorMessage)}')
				errorBox.formattedText = errorMessage
		elif errorBox.text:
			log(f'User input error cleared')
			errorBox.formattedText = ''

		return errorMessage is None

	def defaultParams(self) -> BoxJointParameters:
		return BoxJointParameters()

	def paramsToInputs(self, params: BoxJointParameters, commandInputs: adsk.core.CommandInputs):
		facesInput: adsk.core.SelectionCommandInput = commandInputs.itemById('faces')
		facesInput.clearSelection()
		for face in params.faces:
			facesInput.addSelection(face.entity)

		commandInputs.itemById('minFingers').expression = params.minFingers.expression
		commandInputs.itemById('maxFingers').expression = params.maxFingers.expression
		commandInputs.itemById('minFingerWidth').expression = params.minFingerWidth.expression
		commandInputs.itemById('maxFingerWidth').expression = params.maxFingerWidth.expression
		commandInputs.itemById('fingerRatio').expression = params.fingerRatio.expression
		commandInputs.itemById('margin').expression = params.margin.expression
		commandInputs.itemById('clearanceAxial').expression = params.clearanceAxial.expression
		commandInputs.itemById('clearanceLateral').expression = params.clearanceLateral.expression

		commandInputs.itemById('halfBlind').value = params.halfBlind
		for item in commandInputs.itemById('blindDepthMode').listItems:
			item.isSelected = (item.name == 'Absolute') == (params.blindDepthMode == 'absolute')
		commandInputs.itemById('blindDepthPercent').expression = params.blindDepthPercent.expression
		commandInputs.itemById('blindDepthAbsolute').expression = params.blindDepthAbsolute.expression
		commandInputs.itemById('blindTipClearance').expression = params.blindTipClearance.expression
		self._updateBlindDepthVisibility(commandInputs)

	def inputsToParams(self, commandInputs: adsk.core.CommandInputs) -> BoxJointParameters:
		facesInput: adsk.core.SelectionCommandInput = commandInputs.itemById('faces')
		faces = []
		for i in range(0, facesInput.selectionCount):
			faces.append(EntityRef(facesInput.selection(i).entity))

		return BoxJointParameters(
			faces=faces,
			minFingers=Parameter(commandInputs.itemById('minFingers')),
			maxFingers=Parameter(commandInputs.itemById('maxFingers')),
			minFingerWidth=Parameter(commandInputs.itemById('minFingerWidth')),
			maxFingerWidth=Parameter(commandInputs.itemById('maxFingerWidth')),
			fingerRatio=Parameter(commandInputs.itemById('fingerRatio')),
			margin=Parameter(commandInputs.itemById('margin')),
			clearanceAxial=Parameter(commandInputs.itemById('clearanceAxial')),
			clearanceLateral=Parameter(commandInputs.itemById('clearanceLateral')),
			halfBlind=commandInputs.itemById('halfBlind').value,
			blindDepthMode='absolute'
				if commandInputs.itemById('blindDepthMode').selectedItem.name == 'Absolute'
				else 'percentage',
			blindDepthPercent=Parameter(commandInputs.itemById('blindDepthPercent')),
			blindDepthAbsolute=Parameter(commandInputs.itemById('blindDepthAbsolute')),
			blindTipClearance=Parameter(commandInputs.itemById('blindTipClearance')),
		)

	def customFeatureToParams(
			self,
			feature: adsk.fusion.CustomFeature,
			parameters: dict[str, Union[adsk.fusion.CustomFeatureParameter, Parameter]],
	) -> BoxJointParameters:
		customNamedValues = feature.customNamedValues

		faces = [EntityRef(token) for token in
			customNamedValues.value('faces').split()]

		try:
			halfBlind = customNamedValues.value('halfBlind') == 'true'
		except:
			halfBlind = False
		try:
			blindDepthMode = customNamedValues.value('blindDepthMode')
		except:
			blindDepthMode = 'percentage'

		zeroLength = Parameter.length(0)
		return BoxJointParameters(
			faces=faces,
			minFingers=Parameter(parameters.get('minFingers')),
			maxFingers=Parameter(parameters.get('maxFingers')),
			minFingerWidth=Parameter(parameters.get('minFingerWidth')),
			maxFingerWidth=Parameter(parameters.get('maxFingerWidth')),
			fingerRatio=Parameter(parameters.get('fingerRatio', 0.5)),
			margin=Parameter(parameters.get('margin', zeroLength)),
			clearanceAxial=Parameter(parameters.get('clearanceAxial', zeroLength)),
			clearanceLateral=Parameter(parameters.get('clearanceLateral', zeroLength)),
			halfBlind=halfBlind,
			blindDepthMode=blindDepthMode,
			blindDepthPercent=Parameter(parameters.get('blindDepthPercent', 20)),
			blindDepthAbsolute=Parameter(parameters.get('blindDepthAbsolute', Parameter.length(centimeters=0.5))),
			blindTipClearance=Parameter(parameters.get('blindTipClearance', zeroLength)),
		)

	def getCustomParameters(self, params: BoxJointParameters) -> dict[str, Parameter]:
		return {
			'minFingers': params.minFingers,
			'maxFingers': params.maxFingers,
			'minFingerWidth': params.minFingerWidth,
			'maxFingerWidth': params.maxFingerWidth,
			'fingerRatio': params.fingerRatio,
			'margin': params.margin,
			'clearanceAxial': params.clearanceAxial,
			'clearanceLateral': params.clearanceLateral,
			'blindDepthPercent': params.blindDepthPercent,
			'blindDepthAbsolute': params.blindDepthAbsolute,
			'blindTipClearance': params.blindTipClearance,
		}

	def getCustomParameterDescriptions(self) -> dict[str, str]:
		return {
			'minFingers': 'Min Fingers',
			'maxFingers': 'Max Fingers',
			'minFingerWidth': 'Min Finger Width',
			'maxFingerWidth': 'Max Finger Width',
			'fingerRatio': 'Finger Ratio',
			'margin': 'Margin',
			'clearanceAxial': 'Axial Clearance',
			'clearanceLateral': 'Lateral Clearance',
			'blindDepthPercent': 'Blind Depth Percent',
			'blindDepthAbsolute': 'Blind Depth Absolute',
			'blindTipClearance': 'Tip Clearance',
		}

	def getCustomNamedValues(self, params: BoxJointParameters) -> dict[str, str]:
		return {
			'faces': ' '.join([face.entityToken for face in params.faces]),
			'halfBlind': 'true' if params.halfBlind else 'false',
			'blindDepthMode': params.blindDepthMode,
		}

	def getDependencies(self, params: BoxJointParameters) -> dict[str, adsk.core.Base]:
		bodies = {}
		for face in params.faces:
			body = face.entity.body
			bodies[body.revisionId] = body
		return {f'body{i}': body for i, body in enumerate(bodies.values())}

	def createOrUpdateChildFeatures(self,
		params: BoxJointParameters,
		existingFeatures: list[adsk.fusion.Feature],
		allowFeatureCreationAndDeletion: bool
	) -> list[adsk.fusion.Feature]:
		baseCombines = computeBoxJoint(params)
		features = baseCombines.createOrUpdate(
			existingFeatures=existingFeatures,
			allowFeatureCreationAndDeletion=allowFeatureCreationAndDeletion)
		return features


def computeBoxJoint(params: BoxJointParameters) -> BaseCombines:
	baseCombines = BaseCombines()

	if len(params.faces) < 2:
		return baseCombines

	# Normalize parameter values.
	faces = [face.entity for face in params.faces]
	# De-duplicate: a face selected/stored twice would make each butting pair
	# get processed twice with identical geometry, and subtracting/unioning
	# that twice over can leave stray sliver artifacts.
	seenFaceTokens = set()
	uniqueFaces = []
	for face in faces:
		if face.entityToken not in seenFaceTokens:
			seenFaceTokens.add(face.entityToken)
			uniqueFaces.append(face)
	faces = uniqueFaces
	log(f'BoxJoint: {len(faces)} selected face(s): ' + ' '.join(
		f'[{i}]{f.body.name!r}:pointOnFace=({f.pointOnFace.x:.4f},{f.pointOnFace.y:.4f},{f.pointOnFace.z:.4f})'
		for i, f in enumerate(faces)))
	minFingers = max(int(params.minFingers.value), 3) | 1
	maxFingers = max(int(params.maxFingers.value) - 1, minFingers) | 1
	minFingerWidth = max(params.minFingerWidth.value, 0.0001)
	maxFingerWidth = max(params.maxFingerWidth.value, minFingerWidth)
	fingerRatio = clamp(params.fingerRatio.value,
		minFingerWidth / (minFingerWidth + maxFingerWidth),
		maxFingerWidth / (minFingerWidth + maxFingerWidth))
	rAB = (1 - fingerRatio) / fingerRatio
	rBA = fingerRatio / (1 - fingerRatio)
	margin = max(params.margin.value, 0)
	clearanceAxial = max(params.clearanceAxial.value, 0)
	clearanceLateral = max(params.clearanceLateral.value, 0)
	halfBlind = params.halfBlind
	blindDepthMode = params.blindDepthMode
	blindDepthPercent = clamp(params.blindDepthPercent.value, 1, 99) / 100
	blindDepthAbsolute = max(params.blindDepthAbsolute.value, 0)
	blindTipClearance = max(params.blindTipClearance.value, 0)

	# Add all possible target bodies in case there are no operations on some.
	for face in faces:
		baseCombines.addTargetBody(face.body)

	# Compute the box joint between each pair of faces.
	for faceA, faceB, buttingFace in getAllButtingFaces(faces):
		bodyA = faceA.body
		bodyB = faceB.body
		log(f'BoxJoint: pair bodyA={bodyA.name!r} bodyB={bodyB.name!r} '
			f'faceA.pointOnFace=({faceA.pointOnFace.x:.4f},{faceA.pointOnFace.y:.4f},{faceA.pointOnFace.z:.4f})')
		planeA: adsk.core.Plane = faceA.geometry
		planeB: adsk.core.Plane = faceB.geometry
		faceAInwardNormal = planeA.normal.copy()
		faceBInwardNormal = planeB.normal.copy()

		# Normalize the orientation of the joint.
		if not faceA.isParamReversed:
			faceAInwardNormal.scaleBy(-1)
			planeA.normal = faceAInwardNormal
		if not faceB.isParamReversed:
			faceBInwardNormal.scaleBy(-1)
			planeB.normal = faceBInwardNormal

		# Define a local coordinate system relative to the axis of the joint.
		outerEdge = planeB.intersectWithPlane(planeA)
		jointOrigin = outerEdge.origin
		jointZAxis = outerEdge.direction
		jointYAxis = faceAInwardNormal
		jointXAxis = faceAInwardNormal.crossProduct(jointZAxis)
		log(f'BoxJoint: pair jointOrigin=({jointOrigin.x:.4f},{jointOrigin.y:.4f},{jointOrigin.z:.4f}) '
			f'jointZAxis=({jointZAxis.x:.4f},{jointZAxis.y:.4f},{jointZAxis.z:.4f})')
		globalToLocal = adsk.core.Matrix3D.create()
		globalToLocal.setToAlignCoordinateSystems(
			fromOrigin=jointOrigin,
			fromXAxis=jointXAxis,
			fromYAxis=jointYAxis,
			fromZAxis=jointZAxis,
			toOrigin=adsk.core.Point3D.create(0, 0, 0),
			toXAxis=adsk.core.Vector3D.create(1, 0, 0),
			toYAxis=adsk.core.Vector3D.create(0, 1, 0),
			toZAxis=adsk.core.Vector3D.create(0, 0, 1))
		localToGlobal = globalToLocal.copy()
		localToGlobal.invert()

		# Sweep the butting face to define the overlapping region between
		# body A and body B where the joint will be created.
		sweepLine = adsk.core.InfiniteLine3D.create(
			jointOrigin, faceBInwardNormal.crossProduct(jointZAxis))
		pB: adsk.core.Point3D = buttingFace.geometry.intersectWithLine(sweepLine)
		sweepVector = pB.vectorTo(jointOrigin)
		overlap = createObliquePrism(buttingFace, sweepVector)
		intersect(overlap, bodyA)
		tempBrepMgr.transform(overlap, globalToLocal)
		overlapBox = overlap.boundingBox
		minX, minY, minZ = overlapBox.minPoint.asArray()
		maxX, maxY, maxZ = overlapBox.maxPoint.asArray()

		# How much material (near the visible face, at minY) stays uncut to hide the joint.
		blindDepth = 0
		tipClearance = 0
		if halfBlind:
			thickness = maxY - minY
			blindDepth = (blindDepthAbsolute if blindDepthMode == 'absolute'
				else thickness * blindDepthPercent)
			blindDepth = clamp(blindDepth, 0, max(thickness - 0.0001, 0))
			# Gap left between the tip of the finger and the bottom of the cavity.
			tipClearance = clamp(blindTipClearance, 0, max(thickness - blindDepth - 0.0001, 0))

		# Compute the number of fingers and their widths.
		lengthWithMargins = maxZ - minZ
		length = lengthWithMargins - 2 * margin
		if fingerRatio < 0.5:
			fingerAWidth = min(minFingerWidth * rAB, maxFingerWidth)
		else:
			fingerAWidth = minFingerWidth
		fingers = min(
			math.floor(2 * (length / fingerAWidth - 1) / (1 + rBA)) | 1,
			maxFingers)
		if fingers < minFingers:
			# Would have too few fingers.
			log(f'BoxJoint: pair skipped, only {fingers} finger(s) fit '
				f'(need {minFingers}) for length={length:.4f}')
			continue
		fingerAWidth = length / ((1 + rBA) * math.floor(fingers / 2) + 1)
		if fingerAWidth > maxFingerWidth:
			fingerAWidth = maxFingerWidth
		fingerBWidth = fingerAWidth * rBA
		if fingerBWidth > maxFingerWidth:
			fingerBWidth = maxFingerWidth
			fingerAWidth = maxFingerWidth * rAB
		length = fingerAWidth + math.floor(fingers / 2) * (fingerAWidth + fingerBWidth)
		margin = (lengthWithMargins - length) / 2
		log(f'BoxJoint: pair sizing fingers={fingers} fingerAWidth={fingerAWidth:.4f} '
			f'fingerBWidth={fingerBWidth:.4f} margin={margin:.4f} length={length:.4f}')

		# Limit axial clearance.
		clearanceAxial = min(clearanceAxial,
			0.99 * fingerAWidth,
			0.99 * fingerBWidth,
			fingerAWidth - 0.0001,
			fingerBWidth - 0.0001)

		# Define various reference points and vectors on the finger cross-section.
		pO = jointOrigin.copy()
		pO.transformBy(globalToLocal)
		pO.z = minZ
		pB.transformBy(globalToLocal)
		pB.z = minZ
		vOB = pO.vectorTo(pB)
		vOBPerp = adsk.core.Vector3D.create(vOB.y, -vOB.x, 0)

		isObtuse = pB.x < pO.x - adsk.core.Application.get().pointTolerance

		if isObtuse:
			# Joint angle is > 90°.
			pI = adsk.core.Point3D.create(maxX + vOB.x, maxY, minZ)
			pA = adsk.core.Point3D.create(maxX, minY, minZ)
			pAe = adsk.core.Point3D.create(max(pI.x, pO.x), minY, minZ)
			lOB = adsk.core.InfiniteLine3D.create(pO, vOB)
			lBeI = adsk.core.InfiniteLine3D.create(pI, vOBPerp)
			pBe = lOB.intersectWithCurve(lBeI)[0]
			if pBe.y < minY:
				pBe = pO
			vOBe = pO.vectorTo(pBe)
			pBe = pO.copy()
			pBe.translateBy(vOBe)
		else:
			# Joint angle is <= 90°.
			pI = adsk.core.Point3D.create(maxX, maxY, minZ)
			pA = adsk.core.Point3D.create(maxX - vOB.x, minY, minZ)
			pAe = pA
			vOBe = vOB
			pBe = pB

		# Reference points for lateral clearance.
		vLateralClearanceA = adsk.core.Vector3D.create(clearanceLateral, 0, 0)
		pAr = pAe.copy()
		pAr.translateBy(vLateralClearanceA)
		pIar = pI.copy()
		pIar.translateBy(vLateralClearanceA)
		vLateralClearanceB = vOB.copy()
		vLateralClearanceB.scaleBy(clearanceLateral / vLateralClearanceB.length)
		pBr = pBe.copy()
		pBr.translateBy(vLateralClearanceB)
		pIbr = pI.copy()
		pIbr.translateBy(vLateralClearanceB)

		# Joint cross-sections.
		crossSection = createFaceFromCurves([
			adsk.core.Line3D.create(pO, pAe),
			adsk.core.Line3D.create(pAe, pI),
			adsk.core.Line3D.create(pI, pB),
			adsk.core.Line3D.create(pB, pO),
		])
		crossSectionA = createFaceFromCurves([
				adsk.core.Line3D.create(pO, pAr),
				adsk.core.Line3D.create(pAr, pIar),
				adsk.core.Line3D.create(pIar, pB),
				adsk.core.Line3D.create(pB, pO),
			])
		if pIbr.isEqualTo(pI):
			crossSectionB = createFaceFromCurves([
				adsk.core.Line3D.create(pO, pAe),
				adsk.core.Line3D.create(pAe, pIbr),
				adsk.core.Line3D.create(pIbr, pBr),
				adsk.core.Line3D.create(pBr, pO),
			])
		else:
			crossSectionB = createFaceFromCurves([
				adsk.core.Line3D.create(pO, pAe),
				adsk.core.Line3D.create(pAe, pI),
				adsk.core.Line3D.create(pI, pIbr),
				adsk.core.Line3D.create(pIbr, pBr),
				adsk.core.Line3D.create(pBr, pO),
			])

		# Create templates for a single B finger.
		fingerACutter = createPrism(crossSectionA, fingerBWidth + clearanceAxial)
		translateZ(fingerACutter, -clearanceAxial / 2)
		fingerBJoiner = createPrism(crossSectionB, fingerBWidth - clearanceAxial)
		translateZ(fingerBJoiner, clearanceAxial / 2)

		if isObtuse:
			# Slope the finger.
			try:
				slopeCrossSection = createFaceFromCurves([
					adsk.core.Line3D.create(pI, pB),
					adsk.core.Line3D.create(pB, pBe),
					adsk.core.Line3D.create(pBe, pI),
				])
				slope = createPrism(slopeCrossSection, fingerBWidth + 2 * (fingerAWidth + margin))
				translateZ(slope, -(fingerAWidth + margin))
				union(fingerACutter, slope)
			except RuntimeError as e:
				# Ignore if slope is too tiny.
				if not any('ASM_WIRE_SELF_INTERSECTS' in arg for arg in e.args):
					raise

		if blindDepth > 0:
			# Clip everything to a half-space starting at the blind boundary, so the
			# near-surface band (from minY to minY + blindDepth) is left untouched,
			# regardless of joint angle or cove shape.
			blindClipBox = createSimpleBox(
				minX - 1000, minY + blindDepth, minZ - 1000,
				2000, 2000, 2000)
			intersect(fingerACutter, blindClipBox)

			# The finger itself is clipped further in by `tipClearance`, so its tip
			# stops short of the cavity's bottom instead of touching it.
			tenonClipBox = blindClipBox
			if tipClearance > 0:
				tenonClipBox = createSimpleBox(
					minX - 1000, minY + blindDepth + tipClearance, minZ - 1000,
					2000, 2000, 2000)
			intersect(fingerBJoiner, tenonClipBox)

		# A single cutter for all B fingers.
		cutterB = createPrism(crossSectionB, lengthWithMargins)
		if blindDepth > 0:
			intersect(cutterB, blindClipBox)

		# Move each finger into its final position and combine with body A and body B.
		for i in range(0, math.floor(fingers / 2)):
			fingerZ = margin + fingerAWidth + i * (fingerAWidth + fingerBWidth)

			# Log the two vertical edges (full local-Y span) where this finger's far
			# wall (constant local X = pI.x) meets its near and far end walls
			# (constant local Z). This corner is always exactly 90 degrees by
			# construction of the joint's local axes, regardless of the joint's
			# acute/obtuse angle -- unlike the X-Y cross-section corner at `pI`
			# itself, whose angle does vary. A future dogbone hole would be drilled
			# along this same vertical edge, so this is the position to verify first.
			_logVerticalEdge(f'finger[{i}] near edge', pI.x, fingerZ, minY, maxY, localToGlobal)
			_logVerticalEdge(f'finger[{i}] far edge', pI.x, fingerZ + fingerBWidth, minY, maxY, localToGlobal)

			# Cut this finger from body A.
			finger = tempBrepMgr.copy(fingerACutter)
			translateZ(finger, fingerZ)
			tempBrepMgr.transform(finger, localToGlobal)
			baseCombines.add(BooleanOperation.difference(
				targetBody=bodyA,
				toolBody=finger))

			# Keep this finger on body B by removing it from the body B cutter.
			finger = tempBrepMgr.copy(fingerBJoiner)
			translateZ(finger, fingerZ)
			difference(cutterB, finger)

		# Add the joint area to body B.
		joinerB = createPrism(crossSection, lengthWithMargins)
		if blindDepth > 0:
			intersect(joinerB, blindClipBox)
		tempBrepMgr.transform(joinerB, localToGlobal)
		intersect(joinerB, bodyA)
		baseCombines.add(BooleanOperation.union(
			targetBody=bodyB,
			toolBody=joinerB))

		# Cut all fingers from body B.
		tempBrepMgr.transform(cutterB, localToGlobal)
		baseCombines.add(BooleanOperation.difference(
			targetBody=bodyB,
			toolBody=cutterB))

	return baseCombines


def getAllButtingFaces(outsideFaces: list[adsk.fusion.BRepFace]) -> list[tuple[
	adsk.fusion.BRepFace, adsk.fusion.BRepFace, adsk.fusion.BRepFace
]]:
	buttingFaces = []
	for faceA, faceB in itertools.permutations(outsideFaces, 2):
		for buttingFace in getButtingFaces(faceA, faceB):
			buttingFaces.append((faceA, faceB, buttingFace))
	return buttingFaces


def getButtingFaces(faceA: adsk.fusion.BRepFace, faceB: adsk.fusion.BRepFace) -> list[adsk.fusion.BRepFace]:
	buttingFaces = []

	if faceA.body == faceB.body:
		# Both faces on same body.
		return buttingFaces
	if faceA.geometry.surfaceType != adsk.core.SurfaceTypes.PlaneSurfaceType:
		# Face A is not planar.
		return buttingFaces
	if faceB.geometry.surfaceType != adsk.core.SurfaceTypes.PlaneSurfaceType:
		# Face B is not planar.
		return buttingFaces

	# Check all planar faces adjacent to face B.
	seenTokens = set()
	for edgeOnFaceB in faceB.edges:
		for candidateButtingFace in edgeOnFaceB.faces:
			if candidateButtingFace == faceB:
				# This is face B itself, not an adjacent face.
				continue
			candidateButtingFaceGeometry = candidateButtingFace.geometry
			if candidateButtingFaceGeometry.surfaceType != adsk.core.SurfaceTypes.PlaneSurfaceType:
				# Not a planar face.
				continue
			if not candidateButtingFaceGeometry.isParallelToPlane(faceA.geometry):
				# Not parallel to face A.
				continue
			if candidateButtingFaceGeometry.isCoPlanarTo(faceA.geometry):
				# There is zero distance to face A.
				continue

			# Check that there is an overlapping exterior face on body A.
			for f in faceA.body.shells[0].faces:
				if f.geometry.surfaceType != adsk.core.SurfaceTypes.PlaneSurfaceType:
					continue
				if not candidateButtingFaceGeometry.isCoPlanarTo(f.geometry):
					continue
				imprint = tempBrepMgr.imprintOverlapBodies(
					tempBrepMgr.copy(candidateButtingFace),
					tempBrepMgr.copy(f),
					False)
				if imprint[3].size() > 0 and candidateButtingFace.entityToken not in seenTokens:
					# This face butts up with a face on body A. `candidateButtingFace`
					# can be reached via more than one edge of `faceB` (or matched
					# against more than one coplanar face `f` on body A), so guard
					# against adding the same butting face twice -- a duplicate joint
					# would subtract/union near-identical geometry twice, which can
					# leave stray sliver artifacts from the boolean kernel.
					# (Compared by `entityToken`, not `==`, since separately-fetched
					# BRepFace wrappers for the same underlying face compare unequal.)
					seenTokens.add(candidateButtingFace.entityToken)
					buttingFaces.append(candidateButtingFace)

	return buttingFaces


def clamp(value, min, max):
	"""
	Clamps the given `value` to be between the given `min` and `max` values.
	"""
	return min if value < min else max if value > max else value


_htmlTagRegex = re.compile('<[^>]*>')
def withoutHtml(string):
	"""
	Removes all HTML tags from the given `string`.
	"""
	return re.sub(_htmlTagRegex, '', string)
