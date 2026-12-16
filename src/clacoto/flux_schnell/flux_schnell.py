import torch
from diffusers import AutoPipelineForText2Image
from PIL import Image, ImageDraw, ImageFont

def add_text_to_image(img, text):
    """Caption a frame — a black plate at the bottom and white text over it.

    Search: caption a frame with a black plate, white text at the bottom of an image, add a subtitle line to a picture

    Args:
        img: a Pillow picture; edited **in place**.
        text: a one-line caption — not wrapped to the frame width, runs past the edge.

    Returns:
        The same picture that came in — for the call chain's convenience.

    ⚠ The name is historical, without the namespace prefix: renaming would break
    neighboring projects, so it is left alone.

    ⚠ The file around it is not a library but a **script**: on import it raises
    SDXL-turbo on the processor and draws eighteen frames into the current
    directory. Importing the module for this one function is out of the question.
    """
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 16)
    except:
        font = ImageFont.load_default()

    # draw the black backing at the bottom
    width, height = img.size
    draw.rectangle([0, height - 40, width, height], fill="black")
    # write the text
    draw.text((10, height - 30), text, font=font, fill="white")
    return img

# Load the turbo model (it is lighter than the standard ones)
pipe = AutoPipelineForText2Image.from_pretrained(
    "stabilityai/sdxl-turbo",
    torch_dtype=torch.float32  # use float32 for the CPU
)

# Setup for running on the processor
pipe.to("cpu")

persons = {
    'robot R-600': 'combat robot, matte gray titanium body, glowing blue visor',
    'bandits': 'in red masks and leather jackets',
}

prompt_default = "B&W comic book style, ink drawing, 320x448"

# The prompt for a black-and-white comic
data = [
    {
        "img_desc": "A heavy robot R-600 sitting in a dark corner of the 'Oil Tank' diner, a single shaft of light illuminating a tiny espresso cup in his massive iron hand, steam rising.",
        "text": "This oil clearly lacked additives, but it was the best espresso in this sector."
    },
    {
        "img_desc": "Close-up of robot R-600's optical sensor flickering from blue to deep violet as he 'drinks', internal gears whirring behind a semi-transparent neck plate.",
        "text": "Taste scan... Notes: tannic, with a hint of rust. I like it."
    },
    {
        "img_desc": "Atmospheric wide shot: a lonely waitress cleaning a neon-lit bar, shadows of ceiling fans spinning, a jukebox in the corner playing silent music.",
        "text": "The silence here was thick enough to cut with a laser."
    },
    {
        "img_desc": "The front window shatters as three bandits with heavy cybernetic implants and shotguns kick the door open, glass raining down like diamonds.",
        "text": "Bam! The loud music gave way to a symphony of broken glass."
    },
    {
        "img_desc": "A bandit with a red mask slams his boot on a table, pointing a sawed-off shotgun at the waitress's head, terror reflected in her eyes.",
        "text": "— All the cash on the table, sweetheart, or I'll turn your brains into digital garbage!"
    },
    {
        "img_desc": "Robot R-600 slowly placing his cup on the saucer, his shoulder servos locking into combat mode with a heavy metallic 'click'.",
        "text": "Directive 4: Protect civilians. Courtesy mode: Disabled."
    },
    {
        "img_desc": "Action freeze-frame: robot R-600 draws a glowing blue energy cannon from his thigh, the first shot ionizing the air with a blinding streak of light.",
        "text": "— You have 0.04 seconds to drop your weapons. Time is up."
    },
    {
        "img_desc": "One bandit is blasted backward through a wooden partition, blue sparks dancing on his armor, debris flying in slow motion.",
        "text": "One down. Accuracy rating: 99.8%."
    },
    {
        "img_desc": "The cafe turns into a war zone, bullets leaving trails in the air, robot R-600 walking through a hailstorm of lead, unmoved and lethal.",
        "text": "Lead is a poor argument against a titanium alloy."
    },
    {
        "img_desc": "The surviving bandits scramble toward a rusted armored van outside, firing blindly over their shoulders in pure panic.",
        "text": "— Run! That's no robot, that's a walking scrap crusher!"
    },
    {
        "img_desc": "Robot R-600 standing in the doorway, the desert sun behind him creating a silhouette, his sensors glowing red as he locks onto the target.",
        "text": "Flight attempt detected. Issuing a fine for speeding."
    },
    {
        "img_desc": "Low-angle shot: robot R-600 looks at his shattered espresso cup and a stain on his metallic chest, his fist clenching with a screech of metal.",
        "text": "That was my favorite cup. And my last clean collar."
    },
    {
        "img_desc": "Robot R-600 marching onto the cracked asphalt, a heavy dust storm beginning to brew, his revolver humming with power.",
        "text": "The desert hides everything. Except my anger."
    },
    {
        "img_desc": "Robot R-600 punching a data spike into a parked interceptor bike, the machine's headlights flashing blue as it wakes up with a roar.",
        "text": "Authorization accepted. Let's take it for a ride."
    },
    {
        "img_desc": "A chase at 200 mph, robot R-600 leaning the bike so low sparks fly, bandits throwing grenades from the van's roof.",
        "text": "— Hey, boys! You dropped your wallet! Returning it now!"
    },
    {
        "img_desc": "Robot R-600 jumps the bike over a dune, firing mid-air, the plasma bolt melting the van's axle in a shower of molten metal.",
        "text": "Aiming point: rear axle. Result: fatal."
    },
    {
        "img_desc": "The van somersaults through the air, crashing into a giant cactus, a massive fireball erupting in the background.",
        "text": "Landing: 3 out of 10. Artistry: zero."
    },
    {
        "img_desc": "Robot R-600 stands over the crawling bandits, the barrel of his gun smoking, his red visor reflecting the flames of the wreck.",
        "text": "— Well, gentlemen. The coffee cost five credits. That will be five thousand. For moral damages and broken crockery."
    }
]

for k, item in enumerate(data):
    # make a copy of the description for modification
    enhanced_desc = item['img_desc']

    # replace character mentions with their detailed descriptions
    for name, description in persons.items():
        name = name.lower()
        enhanced_desc = enhanced_desc.lower()
        if name in enhanced_desc:
            enhanced_desc = enhanced_desc.replace(name, f"{name} ({description})")

    # build the final prompt
    full_prompt = f"{prompt_default}, {enhanced_desc}"

    # generation
    image = pipe(
        prompt=full_prompt,
        num_inference_steps=1,
        guidance_scale=0.0,
        width=320,
        height=448
    ).images[0]

    # overlay the text and save
    image_with_text = add_text_to_image(image, item['text'])
    image_with_text.save(f"story_{k}.png")
    print(f"Frame {k} ready (with persona substitution): {item['text']}")