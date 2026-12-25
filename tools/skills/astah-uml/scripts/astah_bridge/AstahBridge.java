import com.change_vision.jude.api.inf.AstahAPI;
import com.change_vision.jude.api.inf.editor.SequenceDiagramEditor;
import com.change_vision.jude.api.inf.editor.TransactionManager;
import com.change_vision.jude.api.inf.model.*;
import com.change_vision.jude.api.inf.presentation.*;
import com.change_vision.jude.api.inf.project.ProjectAccessor;

import java.io.*;
import java.nio.file.*;
import java.util.*;
import javax.xml.stream.*;

/** Public 7.2 API only. All paths are internal to the wrapper's temporary directory. */
public final class AstahBridge {
    private static final double MESSAGE_STEP = 80;
    // Astah Professional 7.2 extends a sending activation 45 units below a nested send.
    private static final double ACTIVATION_TAIL = 45;

    private final ProjectAccessor api = AstahAPI.getAstahAPI().getProjectAccessor();
    private final String project = new File("project.asta").getAbsolutePath();
    private final XMLStreamWriter out;

    private AstahBridge(OutputStream stream) throws Exception {
        out = XMLOutputFactory.newInstance().createXMLStreamWriter(stream, "UTF-8");
    }

    private static String type(IDiagram d) {
        Class<?>[] types = { ISequenceDiagram.class, IComponentDiagram.class, IDeploymentDiagram.class,
            IClassDiagram.class, IUseCaseDiagram.class, IActivityDiagram.class, ICommunicationDiagram.class,
            ICompositeStructureDiagram.class, IStateMachineDiagram.class, IERDiagram.class,
            IMindMapDiagram.class, IRequirementDiagram.class, IDataFlowDiagram.class };
        for (Class<?> t : types) if (t.isInstance(d)) return t.getSimpleName().substring(1);
        return "Diagram";
    }

    private void attr(String key, String value) throws XMLStreamException {
        if (value != null) out.writeAttribute(key, value);
    }

    private void element(IPresentation p) throws Exception {
        out.writeEmptyElement("element");
        attr("id", p.getID());
        attr("type", p.getType());
        attr("label", p.getLabel());
        IElement model = p.getModel();
        if (model != null) attr("modelId", model.getId());
        if (model instanceof INamedElement) attr("name", ((INamedElement) model).getName());
        if (p instanceof ILinkPresentation) {
            ILinkPresentation link = (ILinkPresentation) p;
            if (model instanceof IMessage && link.getAllPoints().length > 0)
                attr("messageY", Double.toString(link.getAllPoints()[0].getY()));
            if (link.getSource() != null) attr("source", link.getSource().getID());
            if (link.getTarget() != null) attr("target", link.getTarget().getID());
        } else if (p instanceof INodePresentation) {
            INodePresentation node = (INodePresentation) p;
            if (node.getParent() != null) attr("parent", node.getParent().getID());
        }
    }

    private static String messageType(IMessage m) {
        if (m.isReturnMessage()) return "reply";
        if (m.isCreateMessage()) return "create";
        if (m.isDestroyMessage()) return "destroy";
        return m.isAsynchronous() ? "async" : "sync";
    }

    private void inspect(String detailId, boolean newlyCreated) throws Exception {
        api.open(project, true, false, true);
        boolean found = detailId.isEmpty();
        for (INamedElement n : api.findElements(IDiagram.class)) {
            IDiagram d = (IDiagram) n;
            if (!detailId.isEmpty() && !detailId.equals(d.getId())) continue;
            found = true;
            out.writeStartElement("diagram");
            attr("id", d.getId());
            attr("title", d.getName());
            attr("type", type(d));
            if (!detailId.isEmpty()) {
                for (IPresentation p : d.getPresentations()) element(p);
                if (d instanceof ISequenceDiagram) {
                    IInteraction sequence = ((ISequenceDiagram)d).getInteraction();
                    for (ILifeline lane : sequence.getLifelines()) {
                        out.writeEmptyElement("lane");
                        attr("name", lane.getName());
                        if (lane.getBase() != null) attr("base", lane.getBase().getName());
                    }
                    IMessage[] messages = sequence.getMessages();
                    if (newlyCreated && messages.length != api.findElements(IMessage.class).length)
                        throw new IllegalStateException("Unexpected extra message after reopening");
                    for (IMessage msg : messages) {
                        out.writeEmptyElement("message");
                        attr("modelId", msg.getId());
                        attr("messageType", messageType(msg));
                        attr("label", msg.getName());
                        if (msg.getSource() != null) attr("src", msg.getSource().getName());
                        if (msg.getTarget() != null) attr("dst", msg.getTarget().getName());
                    }
                }
            }
            out.writeEndElement();
        }
        if (!found) throw new IllegalArgumentException("Diagram ID not found");
    }

    private static void addReply(SequenceDiagramEditor editor, String label, ILinkPresentation call,
                                 INodePresentation recipient, double y) throws Exception {
        // In 7.2, a reply is anchored at the bottom of the callee's activation.
        // Receiving a separate async callback does not extend that activation.
        // The public API does not let us set activation height or reply points.
        // Reserve space inside this transaction; delete the temporary presentation
        // before creating the real reply. Reopen and check both model and canvas.
        INodePresentation activation = call.getTarget();
        double previous = y - MESSAGE_STEP;
        if (activation.getRectangle().getMaxY() < previous + ACTIVATION_TAIL) {
            ILinkPresentation spacer = editor.createMessage("", activation, recipient, y - ACTIVATION_TAIL);
            editor.deletePresentation(spacer);
        }
        editor.createReturnMessage(label, call);
    }

    private String createSequence() throws Exception {
        List<String> input = Files.readAllLines(Paths.get("sequence.tsv"));
        api.create(project);
        TransactionManager.beginTransaction();
        try {
            SequenceDiagramEditor editor = api.getDiagramEditorFactory().getSequenceDiagramEditor();
            ISequenceDiagram d = editor.createSequenceDiagram(api.getProject(), input.get(0));
            d.setDefinition(input.get(1));
            Map<String,INodePresentation> lanes = new LinkedHashMap<>();
            Map<String,IClass> types = new HashMap<>();
            Deque<ILinkPresentation> calls = new ArrayDeque<>();
            double y = 160;
            for (String line : input.subList(2, input.size())) {
                String[] item = line.split("\t", -1);
                if ("lane".equals(item[0])) {
                    INodePresentation lane = editor.createLifeline(item[2], 120 + 320 * lanes.size());
                    lane.setProperty("fill.color", item[5]);
                    ILifeline model = (ILifeline)lane.getModel();
                    model.setDefinition(item[3] + " · " + item[4]);
                    if (!item[6].isEmpty()) {
                        if (!types.containsKey(item[6])) {
                            IClass type = api.getModelEditorFactory().getBasicModelEditor()
                                    .createClass(api.getProject(), item[6]);
                            types.put(item[6], type);
                        }
                        model.setBase(types.get(item[6]));
                    }
                    lanes.put(item[1], lane);
                } else if ("reply".equals(item[0])) {
                    addReply(editor, item[3], calls.pop(), lanes.get(item[2]), y);
                    y += MESSAGE_STEP;
                } else {
                    // A nested send must start on the activation. Starting on the lifeline
                    // makes Astah draw the outer reply *above* this send.
                    INodePresentation source = lanes.get(item[1]);
                    if (!calls.isEmpty() && source.getModel().getId().equals(
                            ((IMessage)calls.peek().getModel()).getTarget().getId())) {
                        source = calls.peek().getTarget();
                    }
                    ILinkPresentation call = editor.createMessage(item[3], source, lanes.get(item[2]), y);
                    if ("async".equals(item[0])) ((IMessage)call.getModel()).setAsynchronous(true);
                    else calls.push(call);
                    y += MESSAGE_STEP;
                }
            }
            TransactionManager.endTransaction();
            String diagramId = d.getId();
            api.save();
            api.close();
            return diagramId;
        } finally {
            if (TransactionManager.isInTransaction()) TransactionManager.abortTransaction();
        }
    }

    private void run(String action, String id) throws Exception {
        try {
            out.writeStartElement("astah");
            attr("edition", api.getAstahEdition());
            attr("version", api.getAstahVersion());
            attr("api", api.getAstahAPIVersion());
            if ("inspect".equals(action)) inspect(id, false);
            else if ("sequence".equals(action)) inspect(createSequence(), true);
            else if (!"probe".equals(action)) throw new IllegalArgumentException("Unknown action");
            out.writeEndElement();
            out.close();
        } finally {
            if (api.hasProject()) api.close();
        }
    }

    public static void main(String[] args) {
        try (OutputStream stream = Files.newOutputStream(Paths.get("result.xml"))) {
            new AstahBridge(stream).run(args[0], args.length > 1 ? args[1] : "");
        } catch (Throwable e) {
            e.printStackTrace();
            System.exit(1);
        }
        System.exit(0); // Astah may leave event threads running after the project closes.
    }
}
